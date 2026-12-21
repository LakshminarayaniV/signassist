import React, { useState } from "react";
import { Link } from "react-router-dom";
import { signassistApi } from "../services/signassistApi";
import FeedbackBanner from "../components/FeedbackBanner";

export default function RegisterPage() {
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setSuccess("");

    if (!email.trim() || !password) {
      setError("Email and password are required.");
      return;
    }
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      const data = await signassistApi.register({
        email: email.trim(),
        password,
        display_name: displayName.trim(),
      });
      setSuccess(
        data?.detail ||
          "Registration successful. Please check your email to verify your account."
      );
      setPassword("");
      setConfirmPassword("");
    } catch (err) {
      setError(err.message || "Unable to register account.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="sa-login-screen">
      <div className="sa-auth-split">
        <div className="sa-auth-hero sa-auth-hero-light">
          <div className="sa-brand" style={{ padding: 0 }}>
            <div className="sa-brand-mark" aria-hidden="true">S</div>
            <div>
              <div className="sa-brand-title" style={{ fontSize: 20 }}>SignAssist</div>
              <span className="sa-brand-sub" style={{ color: "var(--text-secondary)" }}>
                Gesture. Control. Empower.
              </span>
            </div>
          </div>
          <div>
            <h2 style={{ margin: "0 0 8px", fontSize: 22, fontWeight: 700 }}>Join SignAssist Today</h2>
            <p style={{ margin: 0, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.5 }}>
              Create your free cloud account to sync custom gestures, action mappings, and KNN models across devices.
            </p>
          </div>
        </div>
        <div className="sa-login-card sa-auth-form-pane" style={{ border: "none", boxShadow: "none", maxWidth: "100%" }}>
        <div className="sa-brand" style={{ padding: 0, marginBottom: 20 }}>
          <div className="sa-brand-mark" aria-hidden="true">
            S
          </div>
          <div>
            <h1 className="sa-brand-title" style={{ margin: 0, fontSize: 20 }}>
              Create SignAssist Account
            </h1>
            <span className="sa-brand-sub" style={{ color: "#64748b" }}>
              Register for a free SignAssist cloud account.
            </span>
          </div>
        </div>

        <div style={{ display: "grid", gap: 10, marginBottom: 14 }}>
          <FeedbackBanner type="error" message={error} onDismiss={() => setError("")} />
          <FeedbackBanner type="success" message={success} onDismiss={() => setSuccess("")} />
        </div>

        <form onSubmit={handleSubmit} noValidate>
          <div className="sa-field" style={{ marginBottom: 14 }}>
            <label htmlFor="reg-display-name" className="sa-label">
              Display name (optional)
            </label>
            <input
              id="reg-display-name"
              type="text"
              className="sa-input"
              autoComplete="name"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="Your name"
              disabled={submitting}
            />
          </div>

          <div className="sa-field" style={{ marginBottom: 14 }}>
            <label htmlFor="reg-email" className="sa-label">
              Email address
            </label>
            <input
              id="reg-email"
              type="email"
              className="sa-input"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              required
              disabled={submitting}
            />
          </div>

          <div className="sa-field" style={{ marginBottom: 14 }}>
            <label htmlFor="reg-password" className="sa-label">
              Password
            </label>
            <input
              id="reg-password"
              type="password"
              className="sa-input"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="At least 8 characters"
              required
              disabled={submitting}
            />
          </div>

          <div className="sa-field" style={{ marginBottom: 20 }}>
            <label htmlFor="reg-confirm-password" className="sa-label">
              Confirm password
            </label>
            <input
              id="reg-confirm-password"
              type="password"
              className="sa-input"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Re-enter password"
              required
              disabled={submitting}
            />
          </div>

          <button
            type="submit"
            className="sa-btn sa-btn-primary"
            style={{ width: "100%", padding: "10px 16px" }}
            disabled={submitting}
          >
            {submitting ? "Creating account..." : "Create Account"}
          </button>
        </form>

        <div
          className="sa-card-subtitle"
          style={{ marginTop: 18, textAlign: "center", lineHeight: 1.6 }}
        >
          <p style={{ margin: "0 0 6px" }}>
            Already have an account? <Link to="/login">Sign in</Link>
          </p>
          <p className="sa-auth-trust" style={{ marginBottom: 0 }}>
            Need a new verification link? <Link to="/verify-email">Verify email</Link>
          </p>
        </div>
        </div>
      </div>
    </div>
  );
}
