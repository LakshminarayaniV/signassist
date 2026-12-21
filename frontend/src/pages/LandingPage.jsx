import React from "react";
import { Link } from "react-router-dom";

const FEATURES = [
  { title: "Personalized Hand Gestures", desc: "Register custom gestures tailored to your hand and workflow." },
  { title: "Webcam Hand Tracking", desc: "Real-time 21-landmark hand tracking using MediaPipe and OpenCV." },
  { title: "Mouse, Scroll & Volume", desc: "Control cursor movement, scrolling, system volume, and keyboard shortcuts." },
  { title: "KNN Machine Learning", desc: "Train your personal 127-dimensional KNN classifier locally with 5-frame stability." },
  { title: "Cloud Synchronization", desc: "Sync gestures, action mappings, and validated NPZ models across devices." },
  { title: "Privacy-First Local Processing", desc: "Webcam video never leaves your Windows PC; only synced metadata is stored." },
];

const STEPS = [
  "Create a SignAssist account",
  "Install the Windows desktop application",
  "Register personalized gestures",
  "Collect gesture samples",
  "Train the KNN recognition model",
  "Use gestures to control your computer",
  "Synchronize data with the cloud",
];

export default function LandingPage() {
  return (
    <div style={{ minHeight: "100vh", background: "var(--bg-page)", color: "var(--text-primary)" }}>
      <header style={{ background: "var(--bg-sidebar)", color: "#fff", padding: "16px 24px" }}>
        <div style={{ maxWidth: 1120, margin: "0 auto", display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 16 }}>
          <div className="sa-brand" style={{ padding: 0 }}>
            <div className="sa-brand-mark" aria-hidden="true">S</div>
            <div>
              <span className="sa-brand-title">SignAssist</span>
              <span className="sa-brand-sub">Vision-Based Gesture Control</span>
            </div>
          </div>
          <nav style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 16, fontSize: 14 }}>
            <Link to="/home">Home</Link>
            <Link to="/desktop-app">Desktop App</Link>
            <Link to="/tutorials">Tutorials</Link>
            <Link to="/login">Login</Link>
            <Link to="/register" className="sa-btn sa-btn-primary">Get Started</Link>
          </nav>
        </div>
      </header>

      <main style={{ maxWidth: 1120, margin: "0 auto", padding: "48px 24px", display: "grid", gap: 48 }}>
        <section className="sa-card" style={{ padding: 36, textAlign: "center" }}>
          <span className="sa-badge sa-badge-brand" style={{ marginBottom: 14 }}>Free &amp; Offline-First</span>
          <h1 style={{ fontSize: 36, margin: "0 0 14px", letterSpacing: "-0.02em" }}>
            Control Your Computer with Hand Gestures.
          </h1>
          <p style={{ maxWidth: 680, margin: "0 auto 24px", color: "var(--text-secondary)", fontSize: 16, lineHeight: 1.6 }}>
            SignAssist uses computer vision and personalized KNN hand-gesture recognition to control mouse movement, scrolling, volume, and keyboard shortcuts from your webcam.
          </p>
          <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "center", gap: 12 }}>
            <Link to="/register" className="sa-btn sa-btn-primary">Get Started</Link>
            <Link to="/desktop-app" className="sa-btn sa-btn-secondary">Download Desktop</Link>
          </div>
        </section>

        <section id="features">
          <h2 className="sa-card-title" style={{ fontSize: 22, marginBottom: 16 }}>Core Features</h2>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 16 }}>
            {FEATURES.map((f) => (
              <div key={f.title} className="sa-card" style={{ padding: 20 }}>
                <h3 style={{ margin: "0 0 8px", fontSize: 16 }}>{f.title}</h3>
                <p style={{ margin: 0, fontSize: 14, color: "var(--text-secondary)", lineHeight: 1.5 }}>{f.desc}</p>
              </div>
            ))}
          </div>
        </section>

        <section id="how-it-works" className="sa-card" style={{ padding: 28 }}>
          <h2 className="sa-card-title" style={{ fontSize: 22, marginBottom: 16 }}>How It Works</h2>
          <ol style={{ margin: 0, paddingLeft: 20, display: "grid", gap: 10, color: "var(--text-secondary)", fontSize: 15 }}>
            {STEPS.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
        </section>
      </main>

      <footer style={{ borderTop: "1px solid var(--border)", padding: "24px", textAlign: "center", fontSize: 13, color: "var(--text-muted)" }}>
        <Link to="/privacy">Privacy Policy</Link>
        {" · "}
        <Link to="/terms">Terms of Use</Link>
        {" · "}
        <Link to="/login">Sign In</Link>
      </footer>
    </div>
  );
}
