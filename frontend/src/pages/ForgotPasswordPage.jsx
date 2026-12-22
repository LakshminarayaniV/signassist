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
      <div className="sa-login-card">
        <div style={{ textAlign: "center", marginBottom: 20 }}>
          <div className="sa-auth-icon-circle" aria-hidden="true">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
              <rect x="4" y="11" width="16" height="10" rx="2" />
              <path d="M8 11V7a4 4 0 0 1 8 0v4" />
            </svg>
          </div>
          <h1 className="sa-brand-title" style={{ margin: "0 0 6px", fontSize: 22 }}>
            Forgot Password
          </h1>
          <span className="sa-brand-sub" style={{ color: "#64748b", fontSize: 13.5 }}>
            Enter your email address to receive a password reset link.
          </span>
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
            style={{ width: "100%", padding: "10px 16px" }}
            disabled={submitting}
          >
            {submitting ? "Sending..." : "Send Reset Link"}
          </button>
        </form>

        <div
          className="sa-card-subtitle"
          style={{ marginTop: 18, textAlign: "center" }}
        >
          Remembered your password? <Link to="/login">Sign in</Link>
        </div>
      </div>
    </div>
  );
}
