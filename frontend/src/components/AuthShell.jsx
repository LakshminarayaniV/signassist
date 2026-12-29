import React, { useState } from "react";
import BrandMark from "./BrandMark";

const TIPS = {
  "✋ Open palm": "Map it to play or pause.",
  "🤏 Pinch": "Map it to a left click.",
  "☝️ Point": "Map it to cursor movement.",
  "✊ Fist": "Map it to mute.",
};

export default function AuthShell({ heading, text, children }) {
  const [pick, setPick] = useState(Object.keys(TIPS)[0]);
  return (
    <div className="au">
      <div className="au-box">
        <div className="au-art">
          <div className="sa-brand" style={{ padding: 0 }}>
            <BrandMark size={40} />
            <div>
              <div className="sa-brand-title">SignAssist</div>
              <span className="sa-brand-sub">Gesture. Control. Empower.</span>
            </div>
          </div>
          <div>
            <h2>{heading}</h2>
            <p className="sa-card-subtitle">{text}</p>
          </div>
          <div>
            <div className="au-chips">
              {Object.keys(TIPS).map((k) => (
                <button key={k} type="button" aria-pressed={k === pick} onClick={() => setPick(k)}>{k}</button>
              ))}
            </div>
            <p className="sa-card-subtitle" aria-live="polite">Example: {TIPS[pick]}</p>
          </div>
        </div>
        <div className="au-form sa-login-card">{children}</div>
      </div>
    </div>
  );
}