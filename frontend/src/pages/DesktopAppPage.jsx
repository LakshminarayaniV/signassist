import React from "react";
import { Link } from "react-router-dom";

export default function DesktopAppPage() {
  const rawUrl = (import.meta.env.VITE_DESKTOP_DOWNLOAD_URL || "").trim();
  const downloadUrl = rawUrl && !/example\.com|placeholder|coming-soon/i.test(rawUrl) ? rawUrl : "";

  return (
    <div className="sa-login-screen">
      <div className="sa-login-card" style={{ maxWidth: 720 }}>
        <div className="sa-page-header">
          <div>
            <h1 className="sa-brand-title" style={{ margin: 0, fontSize: 22 }}>SignAssist Windows Desktop App</h1>
            <p className="sa-page-subtitle">Version 1.0.0 · Offline-first hand gesture recognition &amp; OS control</p>
          </div>
          <span className="sa-badge sa-badge-brand">Windows 10 / 11</span>
        </div>

        <div style={{ display: "grid", gap: 16, fontSize: 14, color: "var(--text-secondary)", lineHeight: 1.6 }}>
          <p style={{ margin: 0 }}>
            The SignAssist Windows application runs MediaPipe hand tracking and KNN gesture recognition locally on your PC, with optional cloud synchronization to your SignAssist account.
          </p>

          <div className="sa-card" style={{ padding: 16, background: "var(--bg-subtle)" }}>
            <strong>System Requirements:</strong> Windows 10 or 11 (64-bit), working webcam, 4 GB RAM minimum.
          </div>

          {downloadUrl ? (
            <div>
              <a href={downloadUrl} className="sa-btn sa-btn-primary" target="_blank" rel="noopener noreferrer">
                Download SignAssist-Setup-1.0.0.exe
              </a>
            </div>
          ) : (
            <div className="sa-card" style={{ padding: 16 }}>
              <span className="sa-badge sa-badge-neutral">Windows installer coming soon</span>
              <p style={{ margin: "8px 0 0" }}>
                Once published to GitHub Releases, the installer download link will appear here. You can also launch SignAssist directly from your Windows Start Menu if already installed.
              </p>
            </div>
          )}

          <div>
            <strong>Installation &amp; Launch:</strong>
            <ol style={{ margin: "8px 0 0", paddingLeft: 20 }}>
              <li>Run <code>SignAssist-Setup-1.0.0.exe</code> and complete the wizard.</li>
              <li>Open <strong>SignAssist</strong> from the Start Menu or Desktop shortcut.</li>
              <li>Sign in locally, then link your Cloud Account in the Sync panel.</li>
            </ol>
          </div>
        </div>

        <div className="sa-auth-trust" style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
          <Link to="/home">Back to Home</Link>
          <Link to="/tutorials">View Tutorials</Link>
          <Link to="/login">Sign In</Link>
        </div>
      </div>
    </div>
  );
}
