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

        <div className="sa-accordion">
          <details open>
            <summary>1. Data We Collect</summary>
            <p>
              When you create a SignAssist cloud account, we store your email address, optional display name, hashed password, linked device metadata, and the gesture definitions, action mappings, and trained KNN model artifacts you choose to sync.
            </p>
          </details>
          <details>
            <summary>2. Camera &amp; Local Processing</summary>
            <p>
              Webcam video and real-time hand-landmark recognition run locally on your Windows device. SignAssist does not upload raw webcam video streams.
            </p>
          </details>
          <details>
            <summary>3. Security &amp; Retention</summary>
            <p>
              Passwords and verification/reset tokens are stored using cryptographic hashes. Browser JWTs remain in memory only.
            </p>
          </details>
          <details>
            <summary>4. Support Contact</summary>
            <p>
              For privacy or account deletion requests, contact{" "}
              <code>{import.meta.env.VITE_SUPPORT_EMAIL || "Support email not configured"}</code>.
            </p>
          </details>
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
