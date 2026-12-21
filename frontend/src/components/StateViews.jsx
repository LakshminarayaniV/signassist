import React from "react";

export function LoadingState({ message = "Loading SignAssist data..." }) {
  return (
    <div className="sa-card sa-state-box" role="status" aria-live="polite">
      <p className="sa-state-title">Loading...</p>
      <p className="sa-state-text">{message}</p>
    </div>
  );
}

export function ErrorState({ title = "Unable to load data", message, onRetry }) {
  return (
    <div className="sa-card sa-state-box" role="alert">
      <p className="sa-state-title">{title}</p>
      <p className="sa-state-text">{message || "Please try again in a moment."}</p>
      {onRetry && (
        <button
          type="button"
          className="sa-btn sa-btn-secondary"
          style={{ marginTop: 14 }}
          onClick={onRetry}
        >
          Retry
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title, message, action }) {
  return (
    <div className="sa-state-box">
      <p className="sa-state-title">{title}</p>
      <p className="sa-state-text">{message}</p>
      {action && <div style={{ marginTop: 14 }}>{action}</div>}
    </div>
  );
}
