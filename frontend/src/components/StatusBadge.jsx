import React from "react";

const TONE_MAP = {
  success: "sa-badge-success",
  warning: "sa-badge-warning",
  danger: "sa-badge-danger",
  brand: "sa-badge-brand",
  neutral: "sa-badge-neutral",
};

export default function StatusBadge({ tone = "neutral", children }) {
  return (
    <span className={`sa-badge ${TONE_MAP[tone] || TONE_MAP.neutral}`}>
      {children}
    </span>
  );
}
