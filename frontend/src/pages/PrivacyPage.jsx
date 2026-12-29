import React from "react";
import { Link } from "react-router-dom";

export default function PrivacyPage() {
  return (
    <div className="sa-login-screen">
      <div className="sa-login-card" style={{ maxWidth: 680 }}>
        <div className="sa-brand" style={{ padding: 0, marginBottom: 16 }}>
          <div className="sa-brand-mark" aria-hidden="true">
            S
          </div>
          <div>
            <h1 className="sa-brand-title" style={{ margin: 0, fontSize: 20 }}>
              SignAssist Privacy Policy
            </h1>
            <span className="sa-brand-sub" style={{ color: "#64748b" }}>
              Free, privacy-first gesture recognition &amp; cloud sync
            </span>
          </div>
          <span className="sa-badge sa-badge-brand" style={{ marginLeft: "auto" }}>
            Privacy-First
          </span>
        </div>

        <div style={{ display: "grid", gap: 12, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.6 }}>
          <p style={{ margin: 0 }}>
            <strong>1. Data We Collect:</strong> When you create a SignAssist cloud account, we store your email address, optional display name, hashed password, linked device metadata, and the gesture definitions, action mappings, and trained KNN model artifacts you choose to sync.
          </p>
          <p style={{ margin: 0 }}>
            <strong>2. Camera &amp; Local Processing:</strong> Webcam video and real-time hand-landmark recognition run locally on your Windows device. SignAssist does not upload raw webcam video streams.
          </p>
          <p style={{ margin: 0 }}>
            <strong>3. Security &amp; Retention:</strong> Passwords and verification/reset tokens are stored using cryptographic hashes. Browser JWTs remain in memory only.
          </p>
          <p style={{ margin: 0 }}>
            <strong>4. Support Contact:</strong> For privacy or account deletion requests, contact{" "}
            <code>{import.meta.env.VITE_SUPPORT_EMAIL || "Support email not configured"}</code>.
          </p>
        </div>

        <div className="sa-card-subtitle" style={{ marginTop: 20, textAlign: "center" }}>
          <Link to="/login">Back to Sign In</Link>
          {" · "}
          <Link to="/terms">Terms of Use</Link>
        </div>
      </div>
    </div>
  );
}
