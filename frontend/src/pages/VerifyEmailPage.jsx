import React, { useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { signassistApi } from "../services/signassistApi";
import FeedbackBanner from "../components/FeedbackBanner";

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const RESEND_COOLDOWN_SEC = 60;
const verificationRequests = new Map();

function verifyTokenOnce(token) {
  if (!verificationRequests.has(token)) {
    verificationRequests.set(token, signassistApi.verifyEmail(token));
  }
  return verificationRequests.get(token);
}

export default function VerifyEmailPage() {
  const [searchParams] = useSearchParams();
  const location = useLocation();
  const initialToken = (searchParams.get("token") || "").trim();
  const initialEmail = searchParams.get("email") || "";
  const initialSent = searchParams.get("sent") === "1";
  const bannerMessage = location.state?.bannerMessage || "";

  const [email, setEmail] = useState(initialEmail);
  const [verifying, setVerifying] = useState(Boolean(initialToken));
  const [resending, setResending] = useState(false);
  const [cooldown, setCooldown] = useState(initialSent ? RESEND_COOLDOWN_SEC : 0);

  const [error, setError] = useState("");
  const [success, setSuccess] = useState(
    initialSent && initialEmail
      ? bannerMessage || "A verification link has been sent to your email address. Please check your inbox."
      : ""
  );
  const [verifiedDone, setVerifiedDone] = useState(false);

  // Cooldown countdown timer for Resend Verification Link
  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = setInterval(() => {
      setCooldown((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => clearInterval(timer);
  }, [cooldown]);

  // Automatic verification when user opens ?token=... link from email
  useEffect(() => {
    let active = true;
    if (!initialToken) {
      setVerifying(false);
      return () => {
        active = false;
      };
    }

    setVerifying(true);
    setError("");

    (async () => {
      try {
        const res = await verifyTokenOnce(initialToken);
        if (active) {
          setSuccess(
            res?.detail || "Email verified successfully. You may now log in."
          );
          setError("");
          setVerifiedDone(true);
        }
      } catch (err) {
        if (active) {
          setError(err?.message || "Invalid or expired verification token.");
          setVerifiedDone(false);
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

  async function handleResend(event) {
    event.preventDefault();
    if (resending || cooldown > 0) return;

    setError("");
    setSuccess("");
    const trimmed = email.trim().toLowerCase();
    if (!trimmed) {
      setError("Please enter your email address.");
      return;
    }
    if (!EMAIL_REGEX.test(trimmed)) {
      setError("Please enter a valid email address.");
      return;
    }

    setResending(true);
    try {
      const res = await signassistApi.resendVerification(trimmed);
      setEmail(trimmed);
      setCooldown(RESEND_COOLDOWN_SEC);
      setSuccess(
        res?.detail ||
          "If an unverified account exists for that email, a new verification link has been sent."
      );
    } catch (err) {
      setError(err?.message || "Unable to send verification email. Please try again.");
    } finally {
      setResending(false);
    }
  }

  return (
    <div className="sa-login-screen">
      <div className="sa-login-card" style={{ maxWidth: 440 }}>
        <div style={{ textAlign: "center", marginBottom: 18 }}>
          <div className="sa-auth-icon-circle" aria-hidden="true">
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <rect x="2" y="4" width="20" height="16" rx="2" />
              <path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7" />
            </svg>
          </div>
          <h1 className="sa-brand-title" style={{ margin: "0 0 6px", fontSize: 22 }}>
            {verifiedDone ? "Email Verified" : "Verify Your Email"}
          </h1>
          <p style={{ margin: 0, fontSize: 13.5, color: "var(--text-secondary)" }}>
            {verifying
              ? "Verifying your email address..."
              : verifiedDone
              ? "Your SignAssist account is now verified."
              : "Open the verification link sent to your email, or request a new link below."}
          </p>
        </div>

        <div style={{ display: "grid", gap: 10, marginBottom: 14 }}>
          {error && <FeedbackBanner tone="error" message={error} />}
          {success && <FeedbackBanner tone="success" message={success} />}
        </div>

        {verifying ? (
          <div style={{ textAlign: "center", padding: "12px 0", color: "var(--text-secondary)" }}>
            Please wait while we verify your token...
          </div>
        ) : verifiedDone ? (
          <div style={{ marginTop: 8 }}>
            <Link
              to="/login"
              className="sa-btn sa-btn-primary"
              style={{ width: "100%", padding: "11px 16px", textAlign: "center", display: "block" }}
            >
              Back to Sign In
            </Link>
          </div>
        ) : (
          <form onSubmit={handleResend} noValidate>
            <div className="sa-field" style={{ marginBottom: 16 }}>
              <label htmlFor="verify-email-input" className="sa-label">
                Email address
              </label>
              <input
                id="verify-email-input"
                className="sa-input"
                type="email"
                autoComplete="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <button
              type="submit"
              className="sa-btn sa-btn-primary"
              style={{ width: "100%", padding: "11px 16px" }}
              disabled={resending || cooldown > 0}
            >
              {resending
                ? "Sending..."
                : cooldown > 0
                ? `Resend Link (${cooldown}s)`
                : "Send Verification Link"}
            </button>
          </form>
        )}

        <div className="sa-card-subtitle" style={{ marginTop: 18, textAlign: "center" }}>
          <Link to="/login" style={{ color: "var(--brand)", fontWeight: 600 }}>
            Back to Sign In
          </Link>
        </div>
      </div>
    </div>
  );
}
