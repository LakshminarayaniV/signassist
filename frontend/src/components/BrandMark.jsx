import React from "react";

export default function BrandMark({ size = 36 }) {
  return (
    <div
      className="sa-brand-mark"
      style={{ width: size, height: size, borderRadius: Math.round(size * 0.3) }}
      aria-hidden="true"
    >
      <svg width={Math.round(size * 0.66)} height={Math.round(size * 0.66)} viewBox="0 0 24 24" fill="none">
        <path
          d="M12 20 5 12M12 20 9 5M12 20l4-14M12 20l7-9"
          stroke="#FFFFFF"
          strokeWidth="1.5"
          strokeLinecap="round"
        />
        {[[5, 12], [9, 5], [16, 6], [19, 11], [12, 20]].map(([x, y]) => (
          <circle key={`${x}-${y}`} cx={x} cy={y} r="2.1" fill="#A9ECD8" />
        ))}
      </svg>
    </div>
  );
}
