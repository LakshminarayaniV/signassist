import React from "react";
import { Link } from "react-router-dom";

export default function TermsPage() {
  return (
    <div className="sa-login-screen">
      <div className="sa-login-card" style={{ maxWidth: 680 }}>
        <div className="sa-brand" style={{ padding: 0, marginBottom: 16 }}>
          <div className="sa-brand-mark" aria-hidden="true">
            S
          </div>
          <div>
            <h1 className="sa-brand-title" style={{ margin: 0, fontSize: 20 }}>
              SignAssist Terms of Use
            </h1>
            <span className="sa-brand-sub" style={{ color: "#64748b" }}>
              Free public software &amp; cloud companion service
            </span>
          </div>
        </div>

        <div style={{ display: "grid", gap: 12, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.6 }}>
          <p style={{ margin: 0 }}>
            <strong>1. Free Service:</strong> SignAssist is provided free of charge for personal and accessibility gesture-control workflows.
          </p>
          <p style={{ margin: 0 }}>
            <strong>2. Acceptable Use:</strong> You agree not to abuse registration, verification, or synchronization endpoints, attempt unauthorized access to other users&apos; data, or upload malformed artifacts.
          </p>
          <p style={{ margin: 0 }}>
            <strong>3. Availability:</strong> The Windows desktop application operates offline-first. Cloud synchronization is provided on a best-effort basis without warranty.
          </p>
          <p style={{ margin: 0 }}>
            <strong>4. Support Contact:</strong> Questions regarding these terms may be sent to{" "}
            <code>{import.meta.env.VITE_SUPPORT_EMAIL || "Support email not configured"}</code>.
          </p>
        </div>

        <div className="sa-card-subtitle" style={{ marginTop: 20, textAlign: "center" }}>
          <Link to="/login">Back to Sign In</Link>
          {" · "}
          <Link to="/privacy">Privacy Policy</Link>
        </div>
      </div>
    </div>
  );
}
