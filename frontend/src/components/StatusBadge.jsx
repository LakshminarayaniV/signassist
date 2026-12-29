import React from "react";

const TONE_MAP = {
  success: "sa-badge-success",
  warning: "sa-badge-warning",
  danger: "sa-badge-danger",
  brand: "sa-badge-brand",
  neutral: "sa-badge-neutral",
};

// `status` and `variant` are used by the Activity History and Profile pages.
export default function StatusBadge({ tone, variant, status, children }) {
  return (
    <span className={`sa-badge ${TONE_MAP[tone || variant] || TONE_MAP.neutral}`}>
      {children ?? status}
    </span>
  );
}
