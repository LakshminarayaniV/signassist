import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { signassistApi } from "../services/signassistApi";
import FeedbackBanner from "../components/FeedbackBanner";

export default function VerifyEmailPage() {
  const [searchParams] = useSearchParams();
  const initialToken = searchParams.get("token") || "";

  const [token, setToken] = useState(initialToken);
  const [verifying, setVerifying] = useState(Boolean(initialToken));
  const [verifyError, setVerifyError] = useState("");
  const [verifySuccess, setVerifySuccess] = useState("");

  const [resendEmail, setResendEmail] = useState("");
  const [resending, setResending] = useState(false);
  const [resendMessage, setResendMessage] = useState("");
  const [resendError, setResendError] = useState("");

  useEffect(() => {
    let active = true;
    if (!initialToken) {
      setVerifying(false);
      return () => {
        active = false;
      };
    }

    (async () => {
      try {
        const res = await signassistApi.verifyEmail(initialToken);
        if (active) {
          setVerifySuccess(res?.detail || "Email verified successfully. You may now log in.");
          setVerifyError("");
        }
      } catch (err) {
        if (active) {
          setVerifyError(err.message || "Invalid or expired verification token.");
        }
      } finally {
        if (active) {
          setVerifying(false);
        }
      }
    })();

    return () => {
      active = false;
    };
  }, [initialToken]);

  async function handleManualVerify(event) {
    event.preventDefault();
    setVerifyError("");
    setVerifySuccess("");
    if (!token.trim()) {
      setVerifyError("Please enter a verification token.");
      return;
    }
    setVerifying(true);
    try {
      const res = await signassistApi.verifyEmail(token.trim());
      setVerifySuccess(res?.detail || "Email verified successfully. You may now log in.");
    } catch (err) {
      setVerifyError(err.message || "Invalid or expired verification token.");
    } finally {
      setVerifying(false);
    }
  }

  async function handleResend(event) {
    event.preventDefault();
    setResendError("");
    setResendMessage("");
    if (!resendEmail.trim()) {
      setResendError("Please enter your email address.");
      return;
    }
    setResending(true);
    try {
      const res = await signassistApi.resendVerification(resendEmail.trim());
      setResendMessage(
        res?.detail ||
          "If an unverified account exists for that email, a new verification link has been sent."
      );
    } catch (err) {
      setResendError(err.message || "Unable to resend verification email.");
    } finally {
      setResending(false);
    }
  }

  return (
    <div className="sa-login-screen">
      <div className="sa-login-card">
        <div style={{ textAlign: "center", marginBottom: 20 }}>
          <div className="sa-auth-icon-circle" aria-hidden="true">
            <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
              <rect x="2" y="4" width="20" height="16" rx="2" />
              <path d="m22 7-10 6L2 7" />
            </svg>
          </div>
          <h1 className="sa-brand-title" style={{ margin: "0 0 6px", fontSize: 22 }}>
            Verify Email
          </h1>
          <span className="sa-brand-sub" style={{ color: "#64748b", fontSize: 13.5 }}>
            Confirm your email address to activate your SignAssist account.
          </span>
        </div>

        <div style={{ display: "grid", gap: 10, marginBottom: 14 }}>
          <FeedbackBanner type="error" message={verifyError} onDismiss={() => setVerifyError("")} />
          <FeedbackBanner type="success" message={verifySuccess} onDismiss={() => setVerifySuccess("")} />
        </div>

        {verifying ? (
          <p className="sa-card-subtitle">Verifying your email token...</p>
        ) : !verifySuccess ? (
          <form onSubmit={handleManualVerify} noValidate>
            <div className="sa-field" style={{ marginBottom: 14 }}>
              <label htmlFor="verify-token" className="sa-label">
                Verification token
              </label>
              <input
                id="verify-token"
                type="text"
                className="sa-input"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="Paste verification token"
                disabled={verifying}
              />
            </div>
            <button
              type="submit"
              className="sa-btn sa-btn-primary"
              style={{ width: "100%", padding: "10px 16px" }}
              disabled={verifying}
            >
              Verify Email
            </button>
          </form>
        ) : null}

        <hr style={{ margin: "20px 0", border: "none", borderTop: "1px solid var(--border)" }} />

        <div style={{ display: "grid", gap: 10, marginBottom: 14 }}>
          <FeedbackBanner type="error" message={resendError} onDismiss={() => setResendError("")} />
          <FeedbackBanner type="success" message={resendMessage} onDismiss={() => setResendMessage("")} />
        </div>

        <form onSubmit={handleResend} noValidate>
          <div className="sa-field" style={{ marginBottom: 14 }}>
            <label htmlFor="resend-email" className="sa-label">
              Resend verification email
            </label>
            <input
              id="resend-email"
              type="email"
              className="sa-input"
              value={resendEmail}
              onChange={(e) => setResendEmail(e.target.value)}
              placeholder="you@example.com"
              disabled={resending}
            />
          </div>
          <button
            type="submit"
            className="sa-btn sa-btn-secondary"
            style={{ width: "100%", padding: "10px 16px" }}
            disabled={resending}
          >
            {resending ? "Sending..." : "Resend Verification Email"}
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
