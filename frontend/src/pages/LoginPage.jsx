import React, { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import FeedbackBanner from "../components/FeedbackBanner";

export default function LoginPage() {
  const { login, isLoggingIn, authError, clearAuthError } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [localError, setLocalError] = useState("");

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLocalError("");
    clearAuthError();

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !password) {
      setLocalError("Please enter both your email address and password.");
      return;
    }

    try {
      await login(trimmedEmail, password);
      setPassword("");
    } catch {
      // AuthContext populates authError safely
    }
  };

  const displayedError = localError || authError;

  return (
    <div className="sa-login-screen">
      <div className="sa-auth-split">
        <div className="sa-auth-hero">
          <div className="sa-brand" style={{ padding: 0 }}>
            <div className="sa-brand-mark" aria-hidden="true">S</div>
            <div>
              <div className="sa-brand-title" style={{ fontSize: 20 }}>SignAssist</div>
              <span className="sa-brand-sub" style={{ color: "#e9d5ff" }}>
                Gesture. Control. Empower.
              </span>
            </div>
          </div>
          <div>
            <h2 style={{ margin: "0 0 8px", fontSize: 22, fontWeight: 700 }}>Welcome Back!</h2>
            <p style={{ margin: 0, fontSize: 13.5, color: "#e2e8f0", lineHeight: 1.5 }}>
              Break barriers with AI-powered hand gesture control and seamless cloud synchronization.
            </p>
          </div>
        </div>
        <div className="sa-login-card sa-auth-form-pane" style={{ border: "none", boxShadow: "none", maxWidth: "100%" }}>
        <div className="sa-brand" style={{ padding: 0, marginBottom: 20 }}>
          <div className="sa-brand-mark" aria-hidden="true">
            S
          </div>
          <div>
            <div className="sa-brand-title" style={{ fontSize: 20 }}>
              SignAssist Cloud
            </div>
            <span className="sa-brand-sub" style={{ color: "#64748b" }}>
              Sign in to manage synced gestures, devices & models
            </span>
          </div>
        </div>

        <div style={{ marginBottom: 14 }}>
          <FeedbackBanner
            type="error"
            message={displayedError}
            onDismiss={() => {
              setLocalError("");
              clearAuthError();
            }}
          />
        </div>

        <form onSubmit={handleSubmit} noValidate>
          <div className="sa-field" style={{ marginBottom: 14 }}>
            <label htmlFor="login-email" className="sa-label">
              Cloud Email
            </label>
            <input
              id="login-email"
              type="email"
              className="sa-input"
              autoComplete="username"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={isLoggingIn}
              required
            />
          </div>

          <div className="sa-field" style={{ marginBottom: 20 }}>
            <label htmlFor="login-password" className="sa-label">
              Password
            </label>
            <input
              id="login-password"
              type="password"
              className="sa-input"
              autoComplete="current-password"
              placeholder="Enter your password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={isLoggingIn}
              required
            />
          </div>

          <button
            type="submit"
            className="sa-btn sa-btn-primary"
            style={{ width: "100%", padding: "10px 16px" }}
            disabled={isLoggingIn}
          >
            {isLoggingIn ? "Signing in..." : "Sign In"}
          </button>
        </form>

        <div
          className="sa-card-subtitle"
          style={{ marginTop: 18, textAlign: "center", lineHeight: 1.6 }}
        >
          <p style={{ margin: "0 0 6px" }}>
            <Link to="/register">Create an account</Link>
            {" · "}
            <Link to="/forgot-password">Forgot password?</Link>
            {" · "}
            <Link to="/verify-email">Verify email</Link>
          </p>
          <p style={{ margin: "0 0 6px" }}>
            <Link to="/privacy">Privacy Policy</Link>
            {" · "}
            <Link to="/terms">Terms of Use</Link>
          </p>
          <p className="sa-auth-trust" style={{ marginBottom: 0 }}>
            Tokens stay in memory only and are cleared automatically when you
            close or refresh this tab (refreshing requires signing in again).
          </p>
        </div>
        </div>
      </div>
    </div>
  );
}
