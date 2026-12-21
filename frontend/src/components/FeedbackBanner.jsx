import React from "react";

export default function FeedbackBanner({ type = "info", message, onDismiss }) {
  if (!message) return null;
  const cls =
    type === "success"
      ? "sa-banner-success"
      : type === "error"
      ? "sa-banner-error"
      : "sa-banner-info";

  return (
    <div className={`sa-banner ${cls}`} role={type === "error" ? "alert" : "status"}>
      <span>{message}</span>
      {onDismiss && (
        <button
          type="button"
          className="sa-btn sa-btn-secondary sa-btn-sm"
          onClick={onDismiss}
          aria-label="Dismiss notification"
        >
          Dismiss
        </button>
      )}
    </div>
  );
}
