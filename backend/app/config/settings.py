from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[3]
ENV_FILE = ROOT_DIR / ".env"

# Load root .env without overriding variables already explicitly set in os.environ.
if ENV_FILE.exists():
    load_dotenv(ENV_FILE, override=False)

_DURATION_RE = re.compile(r"^(\d+(?:\.\d+)?)(ms|s|m|h)$")
_BYTES_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(b|kb|kib|mb|mib)$")
_DEV_LOOPBACK_RE = re.compile(
    r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$",
    re.IGNORECASE,
)


def _parse_duration_ms(
    raw_value: str | None,
    default_ms: int,
    min_ms: int = 1000,
    default_unit: str = "s",
) -> int:
    if raw_value is None or str(raw_value).strip() == "":
        return default_ms
    raw = str(raw_value).strip().lower()
    if raw.isdigit():
        num = int(raw)
        if num == 0 and min_ms == 0:
            return 0
        if num > 0:
            ms = num if default_unit == "ms" else num * 1000
            return max(min_ms, ms)
    match = _DURATION_RE.match(raw)
    if not match:
        return default_ms
    amount = float(match.group(1))
    unit = match.group(2)
    factor = {"ms": 1, "s": 1000, "m": 60_000, "h": 3_600_000}[unit]
    return max(min_ms, round(amount * factor))


def _parse_positive_int(
    raw_value: str | None,
    default_val: int,
    min_val: int = 1,
    max_val: int = 10_000_000,
) -> int:
    if raw_value is None or str(raw_value).strip() == "":
        return default_val
    try:
        num = int(str(raw_value).strip())
    except ValueError:
        return default_val
    if num < min_val:
        return default_val
    return min(max_val, num)


def _parse_byte_size(
    raw_value: str | None,
    default_bytes: int,
    min_bytes: int = 1024,
) -> int:
    if raw_value is None or str(raw_value).strip() == "":
        return default_bytes
    raw = str(raw_value).strip().lower()
    if raw.isdigit():
        num = int(raw)
        return num if num >= min_bytes else default_bytes
    match = _BYTES_RE.match(raw)
    if not match:
        return default_bytes
    amount = float(match.group(1))
    unit = match.group(2)
    factor = 1 if unit == "b" else 1024 if unit in ("kb", "kib") else 1024 * 1024
    return max(min_bytes, round(amount * factor))


def redact_mongo_uri(uri: str) -> str:
    if not uri:
        return "<unset>"
    try:
        parsed = urlparse(uri)
        host = parsed.hostname or "unknown-host"
        port_part = f":{parsed.port}" if parsed.port else ""
        return f"{parsed.scheme}://{host}{port_part}{parsed.path or ''}"
    except Exception:
        return "<redacted-mongodb-uri>"


@dataclass(frozen=True)
class ImportLimitsConfig:
    max_files: int
    max_file_bytes: int
    max_total_bytes: int
    request_limit_bytes: int


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    user: str
    password: str
    mail_from: str


@dataclass(frozen=True)
class AiConfig:
    ollama_url: str
    openai_base_url: str
    openai_api_key: str


@dataclass(frozen=True)
class GithubConfig:
    api_base_url: str
    token: str
    concurrency: int
    timeout_ms: int


class Settings:
    root_dir: Path = ROOT_DIR
    frontend_dist_dir: Path = ROOT_DIR / "frontend" / "dist"
    _ephemeral_jwt_secret: str = secrets.token_hex(32)

    @property
    def node_env(self) -> str:
        return os.getenv("NODE_ENV", "development").strip() or "development"

    @property
    def host(self) -> str:
        return os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1"

    @property
    def port(self) -> int:
        return _parse_positive_int(os.getenv("PORT"), 4010, 1, 65535)

    @property
    def mongodb_uri(self) -> str:
        return (
            os.getenv("MONGO_URI", "").strip()
            or os.getenv("MONGODB_URI", "").strip()
        )

    @property
    def mongodb_database(self) -> str:
        explicit = os.getenv("MONGODB_DATABASE", "").strip()
        if explicit:
            return explicit
        uri = self.mongodb_uri
        if uri:
            try:
                parsed = urlparse(uri)
                db_name = parsed.path.lstrip("/").split("/", 1)[0].strip()
                if db_name:
                    return db_name
            except Exception:
                pass
        return "asa_db"

    @property
    def jwt_secret(self) -> str:
        secret = os.getenv("JWT_SECRET", "").strip()
        if secret:
            return secret
        if self.node_env == "production":
            raise RuntimeError("JWT_SECRET must be set in production.")
        return self._ephemeral_jwt_secret

    @property
    def jwt_expiry_seconds(self) -> int:
        return _parse_positive_int(os.getenv("JWT_EXPIRY_SECONDS"), 86400, 60, 2592000)

    @property
    def otp_expiry_ms(self) -> int:
        return _parse_duration_ms(os.getenv("OTP_EXPIRY"), 600_000, 1000, "s")

    @property
    def otp_resend_cooldown_ms(self) -> int:
        return _parse_duration_ms(os.getenv("OTP_RESEND_COOLDOWN"), 30_000, 0, "s")

    @property
    def cookie_secure(self) -> bool:
        return os.getenv("COOKIE_SECURE", "").strip().lower() == "true"

    @property
    def smtp(self) -> SmtpConfig:
        host = os.getenv("SMTP_HOST", "").strip()
        user = os.getenv("SMTP_USER", "").strip()
        mail_from = os.getenv("MAIL_FROM", "").strip() or user
        return SmtpConfig(
            host=host,
            port=_parse_positive_int(os.getenv("SMTP_PORT"), 587, 1, 65535),
            user=user,
            password=os.getenv("SMTP_PASS", ""),
            mail_from=mail_from,
        )

    @property
    def ai(self) -> AiConfig:
        return AiConfig(
            ollama_url=(
                os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").strip()
                or "http://127.0.0.1:11434"
            ).rstrip("/"),
            openai_base_url=(
                os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
                or "https://api.openai.com/v1"
            ).rstrip("/"),
            openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        )

    @property
    def import_limits(self) -> ImportLimitsConfig:
        max_files = _parse_positive_int(os.getenv("IMPORT_MAX_FILES"), 1000, 1, 10000)
        max_file_bytes = _parse_byte_size(
            os.getenv("IMPORT_MAX_FILE_BYTES"), 512 * 1024, 1024
        )
        max_total_bytes = _parse_byte_size(
            os.getenv("IMPORT_MAX_TOTAL_BYTES"), 20 * 1024 * 1024, 1024
        )
        computed_req_limit = max(
            4 * 1024 * 1024,
            round(max_total_bytes * 1.75) + max_files * 512,
        )
        request_limit_bytes = _parse_byte_size(
            os.getenv("IMPORT_REQUEST_LIMIT_BYTES"),
            computed_req_limit,
            max_total_bytes,
        )
        return ImportLimitsConfig(
            max_files=max_files,
            max_file_bytes=max_file_bytes,
            max_total_bytes=max_total_bytes,
            request_limit_bytes=request_limit_bytes,
        )

    @property
    def github(self) -> GithubConfig:
        return GithubConfig(
            api_base_url=(
                os.getenv("GITHUB_API_URL", "https://api.github.com").strip()
                or "https://api.github.com"
            ).rstrip("/"),
            token=os.getenv("GITHUB_TOKEN", "").strip(),
            concurrency=_parse_positive_int(
                os.getenv("GITHUB_CONCURRENCY"), 6, 1, 16
            ),
            timeout_ms=_parse_duration_ms(
                os.getenv("GITHUB_TIMEOUT_MS"), 60_000, 500, "ms"
            ),
        )

    @property
    def cors_origins(self) -> list[str]:
        server_origins = [
            f"http://{self.host}:{self.port}",
            f"http://127.0.0.1:{self.port}",
            f"http://localhost:{self.port}",
        ]
        dev_origins = (
            []
            if self.node_env == "production"
            else [
                "http://127.0.0.1:5173",
                "http://127.0.0.1:5174",
                "http://localhost:5173",
                "http://localhost:5174",
            ]
        )
        custom = [
            s.strip()
            for s in os.getenv("CORS_ORIGIN", "").split(",")
            if s.strip() and s.strip() != "*"
        ]
        return list(dict.fromkeys([*server_origins, *dev_origins, *custom]))

    def is_allowed_origin(self, origin: str | None) -> bool:
        if not origin:
            return True
        if origin in self.cors_origins:
            return True
        if self.node_env != "production" and _DEV_LOOPBACK_RE.match(origin):
            return True
        return False

    def validate_mongo_config(self) -> None:
        uri = self.mongodb_uri
        if not uri:
            raise RuntimeError(
                "MONGO_URI (or MONGODB_URI) is not configured. Set MONGO_URI in .env (e.g. mongodb+srv://<username>:<password>@<cluster>/<database> or mongodb://127.0.0.1:27017)."
            )
        if not (uri.startswith("mongodb://") or uri.startswith("mongodb+srv://")):
            raise RuntimeError(
                "MONGO_URI (or MONGODB_URI) must start with 'mongodb://' or 'mongodb+srv://'."
            )
        if not self.mongodb_database:
            raise RuntimeError("MONGODB_DATABASE must be set.")


settings = Settings()
