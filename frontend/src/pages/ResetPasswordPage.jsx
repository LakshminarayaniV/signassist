import React, { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { signassistApi } from "../services/signassistApi";
import FeedbackBanner from "../components/FeedbackBanner";

export default function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const [token, setToken] = useState(searchParams.get("token") || "");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setSuccess("");
    if (!token.trim()) {
      setError("Reset token is required.");
      return;
    }
    if (newPassword.length < 8) {
      setError("New password must be at least 8 characters.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      const res = await signassistApi.resetPassword(token.trim(), newPassword);
      setSuccess(
        res?.detail ||
          "Password has been reset successfully. Please log in with your new password."
      );
      setNewPassword("");
      setConfirmPassword("");
    } catch (err) {
      setError(err.message || "Unable to reset password.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="sa-login-screen">
      <div className="sa-login-card">
        <div className="sa-brand" style={{ padding: 0, marginBottom: 20 }}>
          <div className="sa-brand-mark" aria-hidden="true">
            S
          </div>
          <div>
            <h1 className="sa-brand-title" style={{ margin: 0, fontSize: 20 }}>
              Reset Password
            </h1>
            <span className="sa-brand-sub" style={{ color: "#64748b" }}>
              Choose a new password for your SignAssist account.
            </span>
          </div>
        </div>

        <div style={{ display: "grid", gap: 10, marginBottom: 14 }}>
          <FeedbackBanner type="error" message={error} onDismiss={() => setError("")} />
          <FeedbackBanner type="success" message={success} onDismiss={() => setSuccess("")} />
        </div>

        <form onSubmit={handleSubmit} noValidate>
          <div className="sa-field" style={{ marginBottom: 14 }}>
            <label htmlFor="reset-token" className="sa-label">
              Reset token
            </label>
            <input
              id="reset-token"
              type="text"
              className="sa-input"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="Paste reset token"
              required
              disabled={submitting}
            />
          </div>

          <div className="sa-field" style={{ marginBottom: 14 }}>
            <label htmlFor="reset-password" className="sa-label">
              New password
            </label>
            <input
              id="reset-password"
              type="password"
              className="sa-input"
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="At least 8 characters"
              required
              disabled={submitting}
            />
          </div>

          <div className="sa-field" style={{ marginBottom: 20 }}>
            <label htmlFor="reset-confirm-password" className="sa-label">
              Confirm new password
            </label>
            <input
              id="reset-confirm-password"
              type="password"
              className="sa-input"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Re-enter new password"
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
            {submitting ? "Resetting..." : "Reset Password"}
          </button>
        </form>

        <div
          className="sa-card-subtitle"
          style={{ marginTop: 18, textAlign: "center" }}
        >
          <Link to="/login">Back to Sign In</Link>
        </div>
      </div>
    </div>
  );
}
