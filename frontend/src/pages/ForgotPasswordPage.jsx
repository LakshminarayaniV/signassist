import React, { useState } from "react";
import { Link } from "react-router-dom";
import { signassistApi } from "../services/signassistApi";
import FeedbackBanner from "../components/FeedbackBanner";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setSuccess("");
    if (!email.trim()) {
      setError("Please enter your email address.");
      return;
    }
    setSubmitting(true);
    try {
      const res = await signassistApi.forgotPassword(email.trim());
      setSuccess(
        res?.detail ||
          "If an account exists for that email, a password reset link has been sent."
      );
    } catch (err) {
      setError(err.message || "Unable to process password reset request.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="sa-login-screen">
      <div className="sa-login-card" style={{ maxWidth: 440 }}>
        <div style={{ textAlign: "center", marginBottom: 18 }}>
          <div className="sa-auth-icon-circle" aria-hidden="true">
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <rect x="3" y="11" width="18" height="11" rx="2" />
              <path d="M7 11V7a5 5 0 0 1 10 0v4" />
            </svg>
          </div>
          <h1 className="sa-brand-title" style={{ margin: "0 0 6px", fontSize: 22 }}>
            Forgot Password
          </h1>
          <p style={{ margin: 0, fontSize: 13.5, color: "var(--text-secondary)" }}>
            Enter your email address and we&apos;ll send you a reset link.
          </p>
        </div>

        <div style={{ display: "grid", gap: 10, marginBottom: 14 }}>
          <FeedbackBanner type="error" message={error} onDismiss={() => setError("")} />
          <FeedbackBanner type="success" message={success} onDismiss={() => setSuccess("")} />
        </div>

        <form onSubmit={handleSubmit} noValidate>
          <div className="sa-field" style={{ marginBottom: 20 }}>
            <label htmlFor="forgot-email" className="sa-label">
              Email address
            </label>
            <input
              id="forgot-email"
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

          <button
            type="submit"
            className="sa-btn sa-btn-primary"
            style={{ width: "100%", padding: "11px 16px" }}
            disabled={submitting}
          >
            {submitting ? "Sending..." : "Send Reset Link"}
          </button>
        </form>

        <div
          className="sa-card-subtitle"
          style={{ marginTop: 18, textAlign: "center" }}
        >
          Remembered your password? <Link to="/login" style={{ color: "var(--brand)", fontWeight: 600 }}>Sign in</Link>
        </div>
      </div>
    </div>
  );
}
