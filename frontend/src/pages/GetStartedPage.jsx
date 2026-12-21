import React from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import StatusBadge from "../components/StatusBadge";
import { resolveDesktopDownloadUrl } from "../components/OnboardingChecklist";

export default function GetStartedPage() {
  const { user } = useAuth();
  const downloadUrl = resolveDesktopDownloadUrl();

  return (
    <>
      <section className="sa-card" aria-label="Welcome to SignAssist">
        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">Welcome to SignAssist — Free Setup Guide</h2>
            <p className="sa-card-subtitle">
              Follow these steps to connect your Windows desktop app, train gestures with your webcam, and manage everything from your cloud dashboard.
            </p>
          </div>
          <StatusBadge tone="success">100% Free</StatusBadge>
        </div>
        <p style={{ margin: 0, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.6 }}>
          Signed in as <strong>{user?.email}</strong>. Both new and existing accounts can revisit this guide at any time.{" "}
          <strong>Desktop vs. Website roles:</strong> Gesture registration, camera sample collection, and KNN training happen inside the <strong>Windows desktop application</strong>. This website manages your cloud account, gesture list, action mappings, linked devices, and model activation.
        </p>
      </section>

      <div className="sa-two-col">
        <section className="sa-card" aria-label="Download and Install Windows App">
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">1. Download &amp; Install Windows App</h2>
              <p className="sa-card-subtitle">Informational step · Offline-first Windows client</p>
            </div>
            <StatusBadge tone="neutral">Desktop Step</StatusBadge>
          </div>

          {downloadUrl ? (
            <div style={{ display: "grid", gap: 10 }}>
              <p style={{ margin: 0, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.6 }}>
                Download the latest Windows SignAssist desktop release, extract or run the installer, and launch <code>main.py</code> (or the packaged executable).
              </p>
              <div>
                <a
                  href={downloadUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="sa-btn sa-btn-primary"
                >
                  Download Windows Installer
                </a>
              </div>
            </div>
          ) : (
            <div style={{ display: "grid", gap: 10 }}>
              <div
                style={{
                  padding: "10px 12px",
                  borderRadius: "var(--radius-sm)",
                  background: "var(--bg-subtle)",
                  fontSize: 13.5,
                  fontWeight: 600,
                }}
              >
                Windows installer coming soon
              </div>
              <p style={{ margin: 0, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.6 }}>
                A public Windows installer release is not published yet. If you are running SignAssist locally from source, launch the desktop application with Python via <code>python signassist/main.py</code>. When an official release URL is configured, the download button will become active here automatically.
              </p>
              <div>
                <button type="button" className="sa-btn sa-btn-secondary" disabled>
                  Windows installer coming soon
                </button>
              </div>
            </div>
          )}
        </section>

        <section className="sa-card" aria-label="Link Desktop Account and Initial Sync">
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">2. Link Desktop Account &amp; Sync</h2>
              <p className="sa-card-subtitle">One verified account across multiple Windows PCs</p>
            </div>
            <StatusBadge tone="brand">Multi-Device</StatusBadge>
          </div>
          <ol style={{ margin: 0, paddingLeft: 18, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.7 }}>
            <li>Open SignAssist on Windows and sign in to your local desktop profile.</li>
            <li>Open <strong>Settings → Cloud Sync</strong> and sign in with your verified email (<strong>{user?.email}</strong>) and password.</li>
            <li>Your desktop registers an isolated HMAC-authenticated device credential in Windows Credential Manager / DPAPI.</li>
            <li>Click <strong>Sync Now</strong> for initial synchronization, or check your device status anytime on the <Link to="/devices" style={{ color: "var(--brand)", fontWeight: 600 }}>Devices page</Link>.</li>
          </ol>
        </section>
      </div>

      <div className="sa-two-col">
        <section className="sa-card" aria-label="Beginner Gesture Registration and KNN Training Guide">
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">3. Register Gestures &amp; Train KNN (Desktop)</h2>
              <p className="sa-card-subtitle">Performed locally on your Windows webcam</p>
            </div>
            <StatusBadge tone="neutral">Desktop Only</StatusBadge>
          </div>
          <ol style={{ margin: 0, paddingLeft: 18, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.7 }}>
            <li>In the Windows desktop app, open <strong>Gesture Registration</strong> and create at least two distinct gestures (e.g. <em>Open Palm</em> and <em>Pinch</em>).</li>
            <li>Capture <strong>30–50 hand landmark samples</strong> per gesture under consistent lighting and slight hand angle variations.</li>
            <li>Click <strong>Train Model</strong> in the desktop app to build your personal KNN classifier (offline-capable, no cloud roundtrip needed during prediction).</li>
            <li>Sync your desktop app so your gesture definitions and NPZ model artifact upload safely to the cloud.</li>
          </ol>
        </section>

        <section className="sa-card" aria-label="Manage Actions and Models on Web">
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">4. Manage Mappings &amp; Models (Website)</h2>
              <p className="sa-card-subtitle">Synchronized across your linked devices</p>
            </div>
            <StatusBadge tone="brand">Web Dashboard</StatusBadge>
          </div>
          <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.7 }}>
            <li>Use <Link to="/gestures" style={{ color: "var(--brand)", fontWeight: 600 }}>Gestures &amp; Mappings</Link> to inspect gesture definitions and bind keyboard shortcuts, media controls, or mouse/scroll actions.</li>
            <li>Use <Link to="/models" style={{ color: "var(--brand)", fontWeight: 600 }}>Models</Link> to validate and activate synced NPZ model versions across your devices.</li>
            <li>Use <Link to="/devices" style={{ color: "var(--brand)", fontWeight: 600 }}>Devices</Link> to review sync timestamps or revoke lost devices.</li>
          </ul>
          <div style={{ marginTop: 14, display: "flex", gap: 8, flexWrap: "wrap" }}>
            <Link to="/" className="sa-btn sa-btn-secondary sa-btn-sm">
              Back to Overview
            </Link>
            <Link to="/gestures" className="sa-btn sa-btn-primary sa-btn-sm">
              Open Gestures &amp; Mappings
            </Link>
          </div>
        </section>
      </div>
    </>
  );
}
