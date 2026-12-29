import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import BrandMark from "../components/BrandMark";

// Illustrative hand poses: 21 points in MediaPipe order (wrist, then thumb to little finger).
const POSES = [
  {
    name: "Open palm",
    action: "Play or pause",
    points: [[160, 300], [118, 276], [86, 244], [64, 212], [46, 184], [122, 190], [108, 138], [100, 104], [94, 74], [158, 182], [158, 124], [158, 86], [158, 52], [192, 190], [204, 138], [212, 104], [218, 74], [222, 208], [246, 172], [260, 148], [272, 124]],
  },
  {
    name: "Pinch",
    action: "Left click",
    points: [[160, 300], [118, 274], [92, 238], [84, 200], [92, 166], [124, 190], [100, 148], [90, 148], [94, 166], [158, 182], [162, 126], [166, 90], [170, 58], [192, 190], [208, 142], [218, 110], [228, 80], [220, 208], [246, 176], [260, 154], [274, 132]],
  },
  {
    name: "Point",
    action: "Move cursor",
    points: [[160, 300], [120, 276], [104, 242], [124, 216], [154, 212], [122, 190], [114, 136], [110, 98], [106, 62], [158, 184], [164, 154], [162, 190], [158, 214], [190, 192], [198, 166], [194, 200], [188, 222], [218, 210], [228, 188], [222, 214], [212, 232]],
  },
  {
    name: "Fist",
    action: "Mute volume",
    points: [[160, 300], [118, 272], [102, 236], [126, 214], [160, 214], [122, 192], [118, 160], [126, 192], [130, 216], [156, 184], [156, 150], [160, 188], [160, 214], [190, 190], [194, 158], [192, 194], [190, 218], [218, 202], [224, 176], [218, 206], [212, 226]],
  },
];

const BONES = [[0, 1, 2, 3, 4], [0, 5, 6, 7, 8], [9, 10, 11, 12], [13, 14, 15, 16], [0, 17, 18, 19, 20], [5, 9, 13, 17]];

function HandDemo() {
  const [index, setIndex] = useState(0);
  const [points, setPoints] = useState(POSES[0].points);
  const current = useRef(POSES[0].points);

  useEffect(() => {
    const from = current.current;
    const to = POSES[index].points;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    let frame;
    let start;
    const step = (time) => {
      start ??= time;
      const t = reduce ? 1 : Math.min(1, (time - start) / 420);
      const eased = 1 - Math.pow(1 - t, 3);
      current.current = from.map(([x, y], i) => [
        x + (to[i][0] - x) * eased,
        y + (to[i][1] - y) * eased,
      ]);
      setPoints(current.current);
      if (t < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [index]);

  return (
    <div className="sa-stage" aria-label="Example gesture preview">
      <svg viewBox="30 30 260 290" aria-hidden="true">
        {BONES.map((bone) => (
          <polyline
            key={bone.join("-")}
            points={bone.map((i) => points[i].join(",")).join(" ")}
            fill="none"
            stroke="rgba(255,255,255,0.35)"
            strokeWidth="2.5"
            strokeLinejoin="round"
          />
        ))}
        {points.map(([x, y], i) => (
          <circle key={i} cx={x} cy={y} r={i % 4 === 0 ? 6 : 4.5} fill="#A9ECD8" />
        ))}
      </svg>
      <div className="sa-stage-result" aria-live="polite">
        <span>Try a gesture</span>
        <span>Example action: <strong>{POSES[index].action}</strong></span>
      </div>
      <div className="sa-stage-picks">
        {POSES.map((pose, i) => (
          <button key={pose.name} type="button" aria-pressed={i === index} onClick={() => setIndex(i)}>
            {pose.name}
          </button>
        ))}
      </div>
    </div>
  );
}

const FEATURES = [
  { badge: "Vision", title: "21-Landmark Hand Tracking", desc: "Real-time webcam hand detection powered by MediaPipe and OpenCV — video frames stay 100% local on your PC." },
  { badge: "ML", title: "Personalized KNN Classifier", desc: "Train your own distance-weighted KNN model with 5-frame prediction stability and confidence thresholds." },
  { badge: "Control", title: "Full Desktop Automation", desc: "Map gestures to cursor movement, clicks, scrolling, system volume, keyboard shortcuts, and app launches." },
  { badge: "Sync", title: "Multi-Device Cloud Sync", desc: "Log in on any Windows PC to automatically restore your gestures, action mappings, training samples, and KNN models." },
  { badge: "History", title: "Cross-Device Activity Timeline", desc: "Every recognized gesture and executed action logs locally with an offline queue and syncs to your cloud dashboard." },
  { badge: "Security", title: "Zero-Trust Device Auth", desc: "SignAssist secures logins, verifies devices, manages access, and protects recognition models from tampering." },
];

const WORKFLOW_STEPS = [
  { step: "1", title: "Create Your Account", desc: "Register on the website and verify your email in seconds." },
  { step: "2", title: "Download SignAssist", desc: "Install the Windows desktop app on PC 1." },
  { step: "3", title: "Register & Train", desc: "Capture hand gesture samples and train your personal KNN model." },
  { step: "4", title: "Auto-Sync to Cloud", desc: "Gestures, mappings, samples, models, and activity sync securely." },
  { step: "5", title: "Restore on Any PC", desc: "Sign in on any PC and resume gesture control immediately." },
];

export default function LandingPage() {
  return (
    <div className="sa-landing">
      <header className="sa-landing-header">
        <div className="sa-landing-container sa-landing-nav-row">
          <Link to="/" className="sa-brand" style={{ padding: 0 }}>
            <BrandMark size={36} />
            <div>
              <span className="sa-brand-title">SignAssist</span>
              <span className="sa-brand-sub">Gesture. Control. Empower.</span>
            </div>
          </Link>
          <nav className="sa-landing-nav" aria-label="Public Navigation">
            <a href="#features">Features</a>
            <a href="#how-it-works">How It Works</a>
            <Link to="/login?next=/desktop-app">Download</Link>
            <Link to="/tutorials">Tutorials</Link>
            <Link to="/login" className="sa-btn sa-btn-secondary sa-btn-sm">Sign In</Link>
            <Link to="/register" className="sa-btn sa-btn-primary sa-btn-sm">Get Started</Link>
          </nav>
        </div>
      </header>

      <main className="sa-landing-container" style={{ padding: "64px 24px 80px", display: "grid", gap: 88 }}>
        <section className="sa-hero">
          <div>
            <h1 className="sa-hero-title">Control Your Computer with Personalized Hand Gestures</h1>
            <p className="sa-hero-subtitle">
              Control your PC with gestures. SignAssist brings intelligent hand gesture recognition, personalized controls, and seamless cloud synchronization together — making your experience consistent across every connected device.
            </p>
            <div className="sa-hero-actions">
              <Link to="/register" className="sa-btn sa-btn-primary">Create Free Account</Link>
              <Link to="/login" className="sa-btn sa-btn-secondary">Sign In to Dashboard</Link>
              <Link to="/login?next=/desktop-app" className="sa-btn sa-btn-secondary">Sign In to Download</Link>
            </div>
          </div>
          <HandDemo />
        </section>

        <section id="features">
          <div style={{ marginBottom: 28 }}>
            <h2 className="sa-section-heading">Built for Speed, Privacy &amp; Multi-Device Sync</h2>
            <p className="sa-page-subtitle">
              Everything you need for touchless desktop control across all your Windows computers.
            </p>
          </div>
          <div className="sa-feature-grid">
            {FEATURES.map((f) => (
              <article key={f.title} className="sa-feature">
                <span className="sa-badge sa-badge-brand">{f.badge}</span>
                <h3>{f.title}</h3>
                <p>{f.desc}</p>
              </article>
            ))}
          </div>
        </section>

        <section id="how-it-works" className="sa-card" style={{ padding: 32 }}>
          <h2 className="sa-section-heading" style={{ marginBottom: 24 }}>How Cross-Device Sync Works</h2>
          <div className="sa-workflow-grid">
            {WORKFLOW_STEPS.map((item) => (
              <div key={item.step} className="sa-workflow-step">
                <div className="sa-workflow-num">{item.step}</div>
                <h3 style={{ margin: "0 0 6px", fontSize: 15 }}>{item.title}</h3>
                <p style={{ margin: 0, fontSize: 13, color: "var(--text-secondary)", lineHeight: 1.5 }}>{item.desc}</p>
              </div>
            ))}
          </div>
        </section>
      </main>

      <footer className="sa-landing-footer">
        <div className="sa-landing-container" style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 12 }}>
          <span>SignAssist — Vision-Based Gesture Control Ecosystem</span>
          <div style={{ display: "flex", gap: 16 }}>

            <Link to="/privacy">Privacy Policy</Link>
            <Link to="/terms">Terms of Use</Link>

          </div>
        </div>
      </footer>
    </div>
  );
}
