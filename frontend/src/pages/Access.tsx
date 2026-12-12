import { useEffect, useState } from "react";
import { Link, Navigate, useLocation, useNavigate, useParams } from "react-router-dom";
import { ArrowRight, Eye, EyeOff } from "lucide-react";
import { Brand, Notice, useTask } from "../components/UI";
import { api, keyStore } from "../services/api";

type AccessLocationState = { status?: string; cooldown?: number } | null;

export default function Access() {
  const { mode = "login" } = useParams(),
    nav = useNavigate(),
    loc = useLocation(),
    locState = (loc.state as AccessLocationState) || null,
    task = useTask();
  const [email, E] = useState(sessionStorage.getItem("asa-email") || ""),
    [pass, P] = useState(""),
    [name, N] = useState(""),
    [confirm, C] = useState(""),
    [code, O] = useState(""),
    [show, S] = useState(false),
    [remember, R] = useState(false),
    [msg, M] = useState(locState?.status || ""),
    [cooldown, setCooldown] = useState(locState?.cooldown || 0),
    [resendDelay, setResendDelay] = useState(30);
  const titles: Record<string, string> = {
    login: "Welcome back",
    register: "Create your account",
    verify: "Verify your identity",
    recover: "Forgot password?",
    reset: "Reset your password",
  };
  const validMode = Object.prototype.hasOwnProperty.call(titles, mode);
  const [delivery, setDelivery] = useState(
    sessionStorage.getItem("asa-delivery") || "",
  );
  const hasPass = ["login", "register", "reset"].includes(mode);

  useEffect(() => {
    if (!validMode || !["verify", "reset"].includes(mode)) return;
    let active = true;
    api<{
      delivery: string;
      otpExpirySeconds: number;
      resendCooldownSeconds: number;
    }>("/auth/delivery")
      .then((info) => {
        if (!active) return;
        sessionStorage.setItem("asa-delivery", info.delivery);
        setDelivery(info.delivery);
        if (typeof info.resendCooldownSeconds === "number") {
          setResendDelay(info.resendCooldownSeconds);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [mode, validMode]);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown((c) => Math.max(0, c - 1)), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  async function submit() {
    M("");
    if ((mode === "register" || mode === "reset") && pass !== confirm)
      throw Error("Passwords must match.");
    const cleanEmail = email.trim().toLowerCase(),
      cleanCode = code.trim();
    if (cleanEmail) sessionStorage.setItem("asa-email", cleanEmail);
    const result = await api<{ delivery: string }>("/auth/" + mode, {
      email: cleanEmail,
      pass,
      code: cleanCode,
      name,
      remember,
    });
    if (mode === "login") {
      keyStore.clear();
      nav("/projects");
      return;
    }
    const next: Record<string, string> = {
      register: "verify",
      recover: "reset",
      verify: "login",
      reset: "login",
    };
    const nextStatus: Record<string, string> = {
      register:
        result.delivery === "email"
          ? "Account created. Enter the 6-digit verification code sent to your email."
          : "Account created. Enter the 6-digit [ASA AUTH] Development OTP printed in the backend terminal.",
      recover:
        result.delivery === "email"
          ? "If an active verified account exists for this email, a 6-digit recovery code was sent. Enter it below with your new password."
          : "If an active verified account exists for this email, a 6-digit [ASA AUTH] Development OTP was logged in the backend terminal. Enter it below with your new password.",
      verify: "Email verified successfully. Sign in to continue.",
      reset: "Password updated successfully. Sign in with your new password.",
    };
    if (mode === "register" || mode === "recover") {
      sessionStorage.setItem("asa-delivery", result.delivery);
      setDelivery(result.delivery);
    }
    nav("/auth/" + next[mode], {
      state: {
        status: nextStatus[mode],
        cooldown: mode === "register" || mode === "recover" ? resendDelay : 0,
      },
    });
  }

  if (!validMode) {
    return <Navigate replace to="/auth/login" />;
  }

  return (
    <main className="access">
      <section className="authform" aria-labelledby="auth-title">
        <div className="authbrand">
          <Brand />
        </div>
        <h1 id="auth-title">{titles[mode] || "Sign in"}</h1>
        <p>
          {
            (
              {
                login: "Sign in to your security workspace.",
                register: "Set up your ASA workspace access.",
                recover: "Request a one-time recovery code.",
                verify: "Enter the six-digit verification code.",
                reset: "Enter your recovery code and new password.",
              } as Record<string, string>
            )[mode]
          }
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void task.act(submit);
          }}
        >
          {mode === "register" && (
            <label>
              Full name
              <input
                required
                maxLength={80}
                autoComplete="name"
                value={name}
                onChange={(e) => N(e.target.value)}
              />
            </label>
          )}
          <label>
            Email address
            <input
              required
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => E(e.target.value)}
            />
          </label>
          {["verify", "reset"].includes(mode) && (
            <>
              <label>
                One-time code
                <input
                  className="otp"
                  required
                  pattern="[0-9]{6}"
                  inputMode="numeric"
                  maxLength={6}
                  autoComplete="one-time-code"
                  value={code}
                  onChange={(e) =>
                    O(e.target.value.replace(/\D+/g, "").slice(0, 6))
                  }
                />
              </label>
              <small>
                {delivery === "email"
                  ? "Delivery: email (check your inbox and spam folder)."
                  : delivery === "server console"
                    ? "Delivery: server console (SMTP is not configured in .env, so no email was sent — use the [ASA AUTH] Development OTP printed in the backend terminal)."
                    : "Delivery: checking verification channel…"}
              </small>
            </>
          )}
          {hasPass && (
            <label>
              Password
              <div className="password">
                <input
                  required
                  minLength={mode === "login" ? undefined : 10}
                  maxLength={200}
                  type={show ? "text" : "password"}
                  autoComplete={
                    mode === "login" ? "current-password" : "new-password"
                  }
                  value={pass}
                  onChange={(e) => P(e.target.value)}
                />
                <button
                  type="button"
                  aria-label="Toggle password visibility"
                  aria-pressed={show}
                  onClick={() => S(!show)}
                >
                  {show ? <EyeOff /> : <Eye />}
                </button>
              </div>
            </label>
          )}
          {["register", "reset"].includes(mode) && (
            <label>
              Confirm password
              <input
                required
                type="password"
                autoComplete="new-password"
                value={confirm}
                onChange={(e) => C(e.target.value)}
              />
            </label>
          )}
          {mode === "login" && (
            <div className="spread">
              <label className="check">
                <input
                  type="checkbox"
                  checked={remember}
                  onChange={(e) => R(e.target.checked)}
                />
                Remember me
              </label>
              <Link to="/auth/recover">Forgot password?</Link>
            </div>
          )}
          <Notice value={task.error} />
          {msg && (
            <p className="authstatus" role="status">
              {msg}
            </p>
          )}
          <button type="submit" className="primary" disabled={task.busy}>
            {task.busy
              ? "Please wait…"
              : (
                  {
                    login: "Sign in",
                    register: "Create account",
                    verify: "Verify account",
                    recover: "Send recovery code",
                    reset: "Save new password",
                  } as Record<string, string>
                )[mode]}{" "}
            <ArrowRight size={17} />
          </button>
        </form>
        <div className="authlinks">
          {mode === "login" ? (
            <>
              <Link to="/auth/register">Create an account</Link>
              <Link to="/auth/verify">Verify account</Link>
            </>
          ) : (
            <>
              <Link to="/auth/login">Back to sign in</Link>
              {mode === "register" && (
                <Link to="/auth/verify">Verify account</Link>
              )}
            </>
          )}
          {(mode === "verify" || mode === "reset") && (
            <button
              type="button"
              className="link"
              disabled={task.busy || cooldown > 0}
              onClick={() =>
                task.act(async () => {
                  M("");
                  const cleanEmail = email.trim().toLowerCase();
                  if (!cleanEmail) {
                    throw Error("Enter your email address first.");
                  }
                  sessionStorage.setItem("asa-email", cleanEmail);
                  const r = await api<{ delivery: string }>(
                    mode === "verify" ? "/auth/resend" : "/auth/recover",
                    { email: cleanEmail },
                  );
                  sessionStorage.setItem("asa-delivery", r.delivery);
                  setDelivery(r.delivery);
                  setCooldown(resendDelay);
                  M(
                    mode === "reset"
                      ? r.delivery === "email"
                        ? "If an active verified account exists for this email, a new recovery code was sent."
                        : "If an active verified account exists for this email, a new [ASA AUTH] Development OTP was logged to the backend console; configure SMTP in .env for email delivery."
                      : r.delivery === "email"
                        ? "A new code was sent to your email."
                        : "Code logged to backend console ([ASA AUTH] Development OTP); configure SMTP in .env for email delivery.",
                  );
                })
              }
            >
              {cooldown > 0 ? `Resend code (${cooldown}s)` : "Resend code"}
            </button>
          )}
        </div>
      </section>
    </main>
  );
}
