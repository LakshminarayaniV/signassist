import React from "react";
import { Link } from "react-router-dom";

const GUIDES = [
  { title: "1. Installation & First-Time Setup", desc: "Install the Windows desktop app, create your local account, and verify SQLite initialization." },
  { title: "2. Webcam Configuration", desc: "Connect your webcam and confirm 21-landmark hand tracking is active in the live preview." },
  { title: "3. Gesture Registration & Dataset Collection", desc: "Register custom gestures and capture training samples under normal lighting." },
  { title: "4. KNN Model Training", desc: "Train your 127-dimensional KNN classifier and verify confidence and 5-frame stability." },
  { title: "5. Gesture Mapping & OS Actions", desc: "Bind gestures to mouse control, scrolling, volume control, and keyboard shortcuts." },
  { title: "6. Cloud Synchronization", desc: "Link your desktop app to your cloud account to sync gestures, mappings, and NPZ models." },
];

export default function TutorialsPage() {
  return (
    <div className="sa-login-screen">
      <div className="sa-login-card" style={{ maxWidth: 760 }}>
        <div className="sa-page-header">
          <div>
            <h1 className="sa-brand-title" style={{ margin: 0, fontSize: 22 }}>SignAssist Tutorials</h1>
            <p className="sa-page-subtitle">Step-by-step guides for setup, training, OS actions, and cloud sync</p>
          </div>
          <span className="sa-badge sa-badge-brand">Documentation</span>
        </div>

        <div style={{ display: "grid", gap: 12 }}>
          {GUIDES.map((g) => (
            <div key={g.title} className="sa-card" style={{ padding: 16 }}>
              <h2 style={{ margin: "0 0 6px", fontSize: 15 }}>{g.title}</h2>
              <p style={{ margin: 0, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.5 }}>{g.desc}</p>
            </div>
          ))}
        </div>

        <div className="sa-auth-trust" style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
          <Link to="/home">Back to Home</Link>
          <Link to="/desktop-app">Desktop App</Link>
          <Link to="/login">Sign In</Link>
        </div>
      </div>
    </div>
  );
}
