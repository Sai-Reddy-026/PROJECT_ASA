from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from email.message import EmailMessage
from typing import Any

import aiosmtplib
import jwt
from fastapi import Request, Response

from app.config.settings import settings
from app.models.schemas import strong_password, valid_email
from app.repositories.auth_repo import auth_repo
from app.utils.http import fail

_SESSION_COOKIE_RE = re.compile(r"(?:^|; )asa_session=([0-9a-f]{64})(?:;|$)")


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def hash_password(secret: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(
        secret.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=16384,
        r=8,
        p=1,
        dklen=64,
    ).hex()
    return f"{salt}:{dk}"


def verify_password(secret: str, stored_hash: str) -> bool:
    if ":" not in stored_hash:
        return False
    salt, expected_hex = stored_hash.split(":", 1)
    try:
        expected_bytes = bytes.fromhex(expected_hex)
    except ValueError:
        return False
    candidate = hashlib.scrypt(
        secret.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=16384,
        r=8,
        p=1,
        dklen=64,
    )
    return hmac.compare_digest(candidate, expected_bytes)


def create_access_jwt(user: dict[str, Any]) -> str:
    now = int(time.time())
    payload = {
        "sub": str(user["id"]),
        "email": user["email"],
        "role": user.get("role", "member"),
        "iat": now,
        "exp": now + settings.jwt_expiry_seconds,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_jwt(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


def format_expiry(ttl_ms: int) -> str:
    if ttl_ms < 60_000:
        secs = max(1, round(ttl_ms / 1000))
        return "1 second" if secs == 1 else f"{secs} seconds"
    mins = max(1, round(ttl_ms / 60_000))
    return "1 minute" if mins == 1 else f"{mins} minutes"


def get_otp_delivery_channel() -> str:
    return "email" if settings.smtp.host else "server console"


def extract_session_token(request: Request) -> str:
    cookie_header = request.headers.get("cookie", "")
    match = _SESSION_COOKIE_RE.search(cookie_header)
    return match.group(1) if match else ""


async def _remaining_cooldown_seconds(email: str, purpose: str) -> int:
    cooldown_ms = settings.otp_resend_cooldown_ms
    if cooldown_ms <= 0:
        return 0
    existing = await auth_repo.get_challenge(email, purpose)
    sent_at = int(existing.get("sent_at_ms") or 0) if existing else 0
    if not sent_at:
        return 0
    elapsed = int(time.time() * 1000) - sent_at
    if elapsed >= cooldown_ms:
        return 0
    return max(1, (cooldown_ms - elapsed + 999) // 1000)


async def _enforce_cooldown(email: str, purpose: str) -> None:
    wait_sec = await _remaining_cooldown_seconds(email, purpose)
    if wait_sec > 0:
        fail(429, f"Please wait {wait_sec}s before requesting another code.")


async def _restore_or_clear_challenge(
    email: str, purpose: str, previous: dict[str, Any] | None
) -> None:
    if previous:
        await auth_repo.upsert_challenge(
            email=previous["email"],
            purpose=previous["purpose"],
            code_hash=previous["code_hash"],
            expires_ms=int(previous["expires_ms"]),
            sent_at_ms=int(previous.get("sent_at_ms") or 0),
            tries=int(previous.get("tries") or 0),
        )
    else:
        await auth_repo.delete_challenge(email, purpose)


async def issue_challenge(
    email: str, purpose: str, check_cooldown: bool = False
) -> None:
    if check_cooldown:
        await _enforce_cooldown(email, purpose)

    code = str(secrets.randbelow(900_000) + 100_000)
    ttl_ms = settings.otp_expiry_ms
    now_ms = int(time.time() * 1000)
    previous = await auth_repo.get_challenge(email, purpose)

    await auth_repo.upsert_challenge(
        email=email,
        purpose=purpose,
        code_hash=digest(code),
        expires_ms=now_ms + ttl_ms,
        sent_at_ms=now_ms,
        tries=0,
    )

    smtp = settings.smtp
    if smtp.host:
        if not smtp.mail_from:
            await _restore_or_clear_challenge(email, purpose, previous)
            fail(503, "Configure MAIL_FROM or SMTP_USER for SMTP email delivery.")

        ttl_label = format_expiry(ttl_ms)
        msg = EmailMessage()
        msg["From"] = smtp.mail_from
        msg["To"] = email
        msg["Subject"] = "ASA verification code"
        msg.set_content(f"Your ASA code is {code}. Expires in {ttl_label}.")

        try:
            response = await aiosmtplib.send(
                msg,
                hostname=smtp.host,
                port=smtp.port,
                username=smtp.user or None,
                password=smtp.password or None,
                use_tls=smtp.port == 465,
                start_tls=smtp.port == 587,
                timeout=10.0,
            )
            rejected = response[0] if isinstance(response, tuple) else {}
            if rejected:
                raise RuntimeError("Recipient rejected by SMTP server.")
            print(f"[ASA AUTH] Verification email dispatched via SMTP to {email}")
        except Exception as exc:
            await _restore_or_clear_challenge(email, purpose, previous)
            print("[SMTP delivery failed]", str(exc))
            fail(503, "Mail delivery failed. Check SMTP settings and resend the code.")
    elif settings.node_env != "production":
        print("[ASA AUTH] OTP generated successfully.")
        print(f"[ASA AUTH] Email: {email}")
        print(f"[ASA AUTH] Purpose: {purpose}")
        print(f"[ASA AUTH] Development OTP: {code}")
        print(f"[ASA AUTH] Expires in: {format_expiry(ttl_ms)}")
    else:
        await auth_repo.delete_challenge(email, purpose)
        fail(503, "Configure SMTP for account verification.")


async def verify_challenge(email: str, purpose: str, code: Any) -> None:
    clean_code = str(code or "").strip()
    if not re.fullmatch(r"\d{6}", clean_code):
        fail(400, "Enter the 6-digit verification code.")
    challenge = await auth_repo.get_challenge(email, purpose)
    if not challenge:
        fail(400, "No active verification code found. Request a new code.")
    now_ms = int(time.time() * 1000)
    if int(challenge["expires_ms"]) < now_ms:
        await auth_repo.delete_challenge(email, purpose)
        fail(400, "Verification code expired. Request a new code.")
    if int(challenge.get("tries") or 0) >= 5:
        await auth_repo.delete_challenge(email, purpose)
        fail(400, "Too many failed attempts. Request a new verification code.")

    await auth_repo.increment_challenge_tries(email, purpose)
    if not hmac.compare_digest(digest(clean_code), str(challenge["code_hash"])):
        fail(400, "Incorrect verification code.")
    await auth_repo.delete_challenge(email, purpose)


async def handle_auth_action(
    action: str, body: dict[str, Any], request: Request, response: Response
) -> dict[str, Any]:
    if action == "logout":
        token = extract_session_token(request)
        if token:
            await auth_repo.delete_session(digest(token))
        response.delete_cookie("asa_session", path="/")
        return {"ok": True}

    email = str(body.get("email") or "").strip().lower()
    name = body.get("name")
    passwd = body.get("pass")
    code = body.get("code")
    remember = bool(body.get("remember"))

    if not valid_email(email):
        fail(400, "Enter a valid email address.")
    user = await auth_repo.find_user_by_email(email)

    if action == "register":
        if (
            not strong_password(passwd)
            or not isinstance(name, str)
            or not name.strip()
            or len(name) > 80
        ):
            fail(400, "Enter a name and a password of 10–200 characters.")
        if user:
            fail(
                409,
                "Account exists. Sign in or use recovery."
                if user.get("verified")
                else "Account already registered and awaiting verification. Use Verify account to enter or resend your code.",
            )
        await auth_repo.create_user(
            email=email,
            name=name.strip(),
            password_hash=hash_password(passwd),
        )
        try:
            await issue_challenge(email, "verify")
        except Exception:
            await auth_repo.delete_challenge(email, "verify")
            await auth_repo.delete_unverified_user(email)
            raise
    elif action == "resend":
        if not user:
            fail(400, "No account found for this email. Create an account first.")
        if user.get("verified"):
            fail(409, "Account is already verified. Please sign in.")
        await issue_challenge(email, "verify", check_cooldown=True)
    elif action == "recover":
        if user and user.get("verified"):
            # Suppress duplicate OTPs during cooldown cleanly without leaking account existence via 429.
            if await _remaining_cooldown_seconds(email, "reset") == 0:
                await issue_challenge(email, "reset", check_cooldown=False)
    elif action == "reset":
        if not strong_password(passwd):
            fail(400, "Use 10–200 characters for your password.")
        await verify_challenge(email, "reset", code)
        if not user:
            fail(400, "Account unavailable.")
        await auth_repo.update_user_password(email, hash_password(passwd))
    elif action == "verify":
        if not user:
            fail(400, "No account found for this email. Create an account first.")
        if user.get("verified"):
            fail(409, "Account is already verified. Please sign in.")
        await verify_challenge(email, "verify", code)
        await auth_repo.verify_user_and_consume_challenge(email, "verify")
    elif action == "login":
        dummy_hash = "unused:" + ("0" * 128)
        stored_hash = user.get("password_hash") if user else dummy_hash
        valid = verify_password(
            passwd if isinstance(passwd, str) else "",
            stored_hash or dummy_hash,
        )
        if not strong_password(passwd) or not valid or not user:
            fail(401, "Email or password is incorrect.")
        if not user.get("verified"):
            fail(403, "Verify your account first.")
        session_key = secrets.token_hex(32)
        age_ms = (30 if remember else 1) * 86_400_000
        await auth_repo.create_session(
            token_hash=digest(session_key),
            user_id=int(user["id"]),
            user_oid=user["_id"],
            expires_ms=int(time.time() * 1000) + age_ms,
        )
        cookie_kwargs: dict[str, Any] = {
            "key": "asa_session",
            "value": session_key,
            "httponly": True,
            "samesite": "strict",
            "secure": settings.cookie_secure,
            "path": "/",
        }
        if remember:
            cookie_kwargs["max_age"] = age_ms // 1000
        response.set_cookie(**cookie_kwargs)
    else:
        fail(404, "Unknown account action.")

    return {
        "ok": True,
        "delivery": get_otp_delivery_channel(),
        "expiresInSeconds": round(settings.otp_expiry_ms / 1000),
    }
