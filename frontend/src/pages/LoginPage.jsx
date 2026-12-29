import React, { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import AuthShell from "../components/AuthShell";
import FeedbackBanner from "../components/FeedbackBanner";

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function LoginPage() {
  const { login, isLoggingIn, authError, clearAuthError } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(true);
  const [fieldErrors, setFieldErrors] = useState({});
  const [localError, setLocalError] = useState("");

  const rawNext = searchParams.get("next") || "";
  const safeNext = rawNext.startsWith("/") && !rawNext.startsWith("//") ? rawNext : "";

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (isLoggingIn) return;

    setLocalError("");
    clearAuthError();

    const trimmedEmail = email.trim();
    const errs = {};
    if (!trimmedEmail) {
      errs.email = "Username or email is required.";
    }
    if (!password) {
      errs.password = "Password is required.";
    }

    setFieldErrors(errs);
    if (Object.keys(errs).length > 0) {
      setLocalError("Please enter both your username or email and password.");
      return;
    }

    try {
      await login(trimmedEmail, password);
      setPassword("");
      if (safeNext) {
        navigate(safeNext, { replace: true });
      }
    } catch {
      // AuthContext populates authError safely
    }
  };

  const displayedError = localError || authError;
  const isUnverifiedError = /verify your email/i.test(displayedError || "");

  return (
    <AuthShell
      heading="Welcome Back!"
      text="Break barriers with intuitive hand gesture control, seamless touchless PC interaction, and automatic cloud synchronization across all your devices."
    >
      <h1>Welcome Back!</h1>
      <p className="sa-card-subtitle">
        Sign in to access your synced gestures, devices &amp; models
      </p>
      <br />
      <FeedbackBanner
        type="error"
        message={displayedError}
        onDismiss={() => {
          setLocalError("");
          clearAuthError();
        }}
      />
      {isUnverifiedError && (
        <div style={{ marginBottom: 12 }}>
          <Link
            to={`/verify-email?email=${encodeURIComponent(email.trim().toLowerCase())}`}
            className="sa-btn sa-btn-secondary sa-btn-sm"
          >
            Verify Email Address
          </Link>
        </div>
      )}

      <form onSubmit={handleSubmit} noValidate>
        <div className="sa-field">
          <label htmlFor="login-email" className="sa-label">
            Username or Email
          </label>
          <input
            id="login-email"
            className="sa-input"
            type="text"
            autoComplete="username"
            placeholder="Username or you@example.com"
            value={email}
            onChange={(e) => {
              setEmail(e.target.value);
              setFieldErrors((p) => ({ ...p, email: "" }));
            }}
            disabled={isLoggingIn}
            required
          />
          {fieldErrors.email && <div className="sa-field-error">{fieldErrors.email}</div>}
        </div>
        <div className="sa-field">
          <label htmlFor="login-password" className="sa-label">
            Password
          </label>
          <div className="sa-input-wrap">
            <input
              id="login-password"
              className="sa-input"
              type={showPassword ? "text" : "password"}
              autoComplete="current-password"
              placeholder="Enter your password"
              value={password}
              onChange={(e) => {
                setPassword(e.target.value);
                setFieldErrors((p) => ({ ...p, password: "" }));
              }}
              disabled={isLoggingIn}
              required
            />
            <button
              type="button"
              className="sa-eye-btn"
              onClick={() => setShowPassword((v) => !v)}
              aria-label={showPassword ? "Hide" : "Show"}
            >
              {showPassword ? "Hide" : "Show"}
            </button>
          </div>
          {fieldErrors.password && <div className="sa-field-error">{fieldErrors.password}</div>}
        </div>
        <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 18, fontSize: 13 }}>
          <label>
            <input
              type="checkbox"
              checked={rememberMe}
              onChange={(e) => setRememberMe(e.target.checked)}
            />{" "}
            Remember me
          </label>
          <Link to="/forgot-password">Forgot password?</Link>
        </div>
        <button type="submit" className="sa-btn sa-btn-primary au-wide" disabled={isLoggingIn}>
          {isLoggingIn ? "Signing in..." : "Sign In"}
        </button>
      </form>
      <div className="au-links">
        <p>
          Don&apos;t have an account? <Link to="/register">Create an account</Link> ·{" "}
          <Link to="/verify-email">Verify email</Link>
        </p>
        <p>
          <Link to="/privacy">Privacy Policy</Link> · <Link to="/terms">Terms of Use</Link>
        </p>
        <p>Tokens stay in memory only and are cleared automatically when you close or refresh this tab.</p>
      </div>
    </AuthShell>
  );
}
