import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { signassistApi } from "../services/signassistApi";
import AuthShell from "../components/AuthShell";
import FeedbackBanner from "../components/FeedbackBanner";

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function RegisterPage() {
  const navigate = useNavigate();
  const [displayName, setDisplayName] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [fieldErrors, setFieldErrors] = useState({});
  const [error, setError] = useState("");
  const [duplicateAction, setDuplicateAction] = useState("");

  function validateForm() {
    const errs = {};
    const trimmedUsername = username.trim();
    const trimmedEmail = email.trim();
    if (!trimmedUsername) {
      errs.username = "Username is required.";
    }
    if (!trimmedEmail) {
      errs.email = "Email address is required.";
    } else if (!EMAIL_REGEX.test(trimmedEmail)) {
      errs.email = "Enter a valid email address.";
    }
    if (!password) {
      errs.password = "Password is required.";
    } else if (password.length < 8) {
      errs.password = "Password must be at least 8 characters.";
    }
    if (!confirmPassword) {
      errs.confirmPassword = "Please confirm your password.";
    } else if (password !== confirmPassword) {
      errs.confirmPassword = "Passwords do not match.";
    }
    return errs;
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (submitting) return;

    setError("");
    setDuplicateAction("");
    const errs = validateForm();
    setFieldErrors(errs);
    if (Object.keys(errs).length > 0) {
      setError(Object.values(errs)[0]);
      return;
    }

    const trimmedEmail = email.trim().toLowerCase();
    setSubmitting(true);
    try {
      const data = await signassistApi.register({
        username: username.trim(),
        email: trimmedEmail,
        password,
        confirm_password: confirmPassword,
        display_name: displayName.trim(),
      });
      navigate(`/verify-email?email=${encodeURIComponent(trimmedEmail)}&sent=1`, {
        replace: true,
        state: {
          bannerMessage:
            data?.detail ||
            "Registration successful. A verification code has been sent to your email address.",
        },
      });
    } catch (err) {
      const msg = err?.message || "Unable to register account.";
      setError(msg);
      if (/not verified/i.test(msg)) {
        setDuplicateAction("unverified");
      } else if (/already exists/i.test(msg)) {
        setDuplicateAction("verified");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell
      heading="Join SignAssist Today"
      text="Create your free SignAssist cloud account to securely sync your personalized gestures, action mappings, trained KNN models, and activity history across all your Windows PCs — keeping your experience connected and up to date."
    >
      <h1>Create SignAssist Account</h1>
      <p className="sa-card-subtitle">
        We&apos;ll send a 6-digit verification code to your email address.
      </p>
      <br />
      <FeedbackBanner type="error" message={error} onDismiss={() => setError("")} />
      {duplicateAction === "verified" && (
        <div style={{ marginBottom: 12 }}>
          <Link to="/login" className="sa-btn sa-btn-secondary sa-btn-sm">
            Go to Sign In
          </Link>
        </div>
      )}
      {duplicateAction === "unverified" && (
        <div style={{ marginBottom: 12 }}>
          <Link
            to={`/verify-email?email=${encodeURIComponent(email.trim().toLowerCase())}`}
            className="sa-btn sa-btn-secondary sa-btn-sm"
          >
            Continue Email Verification
          </Link>
        </div>
      )}

      <form onSubmit={handleSubmit} noValidate>
        <div className="sa-field">
          <label htmlFor="reg-display-name" className="sa-label">
            Display name (optional)
          </label>
          <input
            id="reg-display-name"
            className="sa-input"
            type="text"
            autoComplete="name"
            placeholder="Your full name"
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            disabled={submitting}
          />
        </div>

        <div className="sa-field">
          <label htmlFor="reg-username" className="sa-label">
            Username
          </label>
          <input
            id="reg-username"
            className="sa-input"
            type="text"
            autoComplete="username"
            placeholder="Choose a unique username"
            value={username}
            onChange={(e) => {
              setUsername(e.target.value);
              setFieldErrors((p) => ({ ...p, username: "" }));
            }}
            required
          />
          {fieldErrors.username && <div className="sa-field-error">{fieldErrors.username}</div>}
        </div>

        <div className="sa-field">
          <label htmlFor="reg-email" className="sa-label">
            Email address
          </label>
          <input
            id="reg-email"
            className="sa-input"
            type="email"
            autoComplete="email"
            placeholder="you@example.com"
            value={email}
            onChange={(e) => {
              setEmail(e.target.value);
              setFieldErrors((p) => ({ ...p, email: "" }));
            }}
            disabled={submitting}
            required
          />
          {fieldErrors.email && <div className="sa-field-error">{fieldErrors.email}</div>}
        </div>

        <div className="sa-field">
          <label htmlFor="reg-password" className="sa-label">
            Password
          </label>
          <div className="sa-input-wrap">
            <input
              id="reg-password"
              className="sa-input"
              type={showPassword ? "text" : "password"}
              autoComplete="new-password"
              placeholder="At least 8 characters"
              value={password}
              onChange={(e) => {
                setPassword(e.target.value);
                setFieldErrors((p) => ({ ...p, password: "" }));
              }}
              disabled={submitting}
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

        <div className="au-meter" aria-hidden="true">
          <i style={{ width: `${Math.min(100, password.length * 12.5)}%` }} />
        </div>

        <div className="sa-field">
          <label htmlFor="reg-confirm-password" className="sa-label">
            Confirm password
          </label>
          <div className="sa-input-wrap">
            <input
              id="reg-confirm-password"
              className="sa-input"
              type={showConfirmPassword ? "text" : "password"}
              autoComplete="new-password"
              placeholder="Re-enter password"
              value={confirmPassword}
              onChange={(e) => {
                setConfirmPassword(e.target.value);
                setFieldErrors((p) => ({ ...p, confirmPassword: "" }));
              }}
              disabled={submitting}
              required
            />
            <button
              type="button"
              className="sa-eye-btn"
              onClick={() => setShowConfirmPassword((v) => !v)}
              aria-label={showConfirmPassword ? "Hide confirm" : "Show confirm"}
            >
              {showConfirmPassword ? "Hide" : "Show"}
            </button>
          </div>
          {fieldErrors.confirmPassword && (
            <div className="sa-field-error">{fieldErrors.confirmPassword}</div>
          )}
        </div>

        <button type="submit" className="sa-btn sa-btn-primary au-wide" disabled={submitting}>
          {submitting ? "Creating account..." : "Create Account"}
        </button>
      </form>

      <div className="au-links">
        <p>
          Already have an account? <Link to="/login">Sign in</Link> ·{" "}
          <Link to="/verify-email">Verify email</Link>
        </p>
        <p>
          <Link to="/privacy">Privacy Policy</Link> · <Link to="/terms">Terms of Use</Link>
        </p>
      </div>
    </AuthShell>
  );
}
