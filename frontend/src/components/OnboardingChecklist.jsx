import React, { useState } from "react";
import { Link } from "react-router-dom";
import StatusBadge from "./StatusBadge";
import { formatDateTime } from "../utils/formatters";

export function resolveDesktopDownloadUrl(rawUrl = import.meta.env.VITE_DESKTOP_DOWNLOAD_URL) {
  const cleaned = typeof rawUrl === "string" ? rawUrl.trim() : "";
  if (!cleaned) return "";
  if (!/^https?:\/\/\S+$/i.test(cleaned)) return "";
  if (/example\.com|placeholder|coming-soon/i.test(cleaned)) return "";
  return cleaned;
}

export function buildVerifiedSteps({ user, devices, gestures, mappings, activeModel }) {
  const activeDevices = (devices || []).filter((d) => d.is_active);
  const activeMappings = (mappings || []).filter((m) => m.is_active);
  const profileReady = Boolean(user?.email_verified !== false && user?.display_name?.trim());

  return [
    {
      id: "profile",
      title: "Verified account & display name",
      verified: profileReady,
      detail: profileReady
        ? `Signed in as ${user?.display_name} (${user?.email})`
        : user?.email_verified === false
        ? "Verify your email address and set a display name below."
        : "Set a display name in the Cloud Profile card below.",
      actionLabel: "Edit Profile",
      actionHref: "#cloud-profile",
    },
    {
      id: "device",
      title: "Desktop device linked & synced",
      verified: activeDevices.length > 0,
      detail:
        activeDevices.length > 0
          ? `${activeDevices.length} active linked device${activeDevices.length === 1 ? "" : "s"}.`
          : "No active device linked in API yet. Sign in under Cloud Sync on your Windows app.",
      actionLabel: activeDevices.length > 0 ? "View Devices" : "Setup Guide",
      actionTo: activeDevices.length > 0 ? "/devices" : "/get-started",
    },
    {
      id: "gestures",
      title: "Gestures registered in cloud",
      verified: (gestures || []).length > 0,
      detail:
        (gestures || []).length > 0
          ? `${gestures.length} gesture${gestures.length === 1 ? "" : "s"} synced to your account.`
          : "0 gestures synced. Record gesture samples in the Windows desktop app or define gestures here.",
      actionLabel: "Manage Gestures",
      actionTo: "/gestures",
    },
    {
      id: "mappings",
      title: "Active gesture-to-action mapping",
      verified: activeMappings.length > 0,
      detail:
        activeMappings.length > 0
          ? `${activeMappings.length} active action mapping${activeMappings.length === 1 ? "" : "s"} configured.`
          : "Bind a gesture to a keyboard, mouse, or media action.",
      actionLabel: "Configure Mappings",
      actionTo: "/gestures",
    },
    {
      id: "model",
      title: "Validated KNN model active",
      verified: Boolean(activeModel),
      detail: activeModel
        ? `${activeModel.pipeline_version} (${activeModel.n_classes} classes, ${activeModel.n_samples} samples).`
        : "Train a KNN model in the Windows desktop app, sync, then activate it in Models.",
      actionLabel: "Manage Models",
      actionTo: "/models",
    },
  ];
}

export default function OnboardingChecklist({
  user,
  devices,
  gestures,
  mappings,
  activeModel,
}) {
  const verifiedSteps = buildVerifiedSteps({
    user,
    devices,
    gestures,
    mappings,
    activeModel,
  });
  const completedCount = verifiedSteps.filter((s) => s.verified).length;
  const allVerified = completedCount === verifiedSteps.length;
  const [collapsed, setCollapsed] = useState(allVerified);

  const latestSyncAt = (devices || [])
    .map((d) => d.last_seen_at)
    .filter(Boolean)
    .sort()
    .pop();

  const downloadUrl = resolveDesktopDownloadUrl();

  return (
    <section className="sa-card" aria-label="Account Onboarding and Sync Status">
      <div className="sa-card-header">
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <h2 className="sa-card-title">Getting Started & Sync Readiness</h2>
            <StatusBadge tone={allVerified ? "success" : "brand"}>
              {completedCount}/{verifiedSteps.length} API Checks Verified
            </StatusBadge>
          </div>
          <p className="sa-card-subtitle">
            {allVerified
              ? "Your cloud account, linked device, gestures, mappings, and active KNN model are ready."
              : "Progress below tracks states verified through your account APIs. Camera sample collection and KNN training run in the Windows desktop app."}
          </p>
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Link to="/get-started" className="sa-btn sa-btn-primary sa-btn-sm">
            Get Started Guide
          </Link>
          <button
            type="button"
            className="sa-btn sa-btn-secondary sa-btn-sm"
            onClick={() => setCollapsed((v) => !v)}
            aria-expanded={!collapsed}
          >
            {collapsed ? "Show Checklist" : "Hide Checklist"}
          </button>
        </div>
      </div>

      {!collapsed && (
        <div style={{ display: "grid", gap: 14 }}>
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              gap: 12,
              alignItems: "center",
              justifyContent: "space-between",
              padding: "10px 12px",
              borderRadius: "var(--radius-sm)",
              background: "var(--bg-subtle)",
              fontSize: 13,
            }}
          >
            <div>
              <strong>Last Cloud Sync Heartbeat:</strong>{" "}
              {latestSyncAt ? formatDateTime(latestSyncAt) : "No sync recorded yet"}
            </div>
            <div>
              {downloadUrl ? (
                <a
                  href={downloadUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="sa-btn sa-btn-secondary sa-btn-sm"
                >
                  Download Windows App
                </a>
              ) : (
                <StatusBadge tone="neutral">Windows installer coming soon</StatusBadge>
              )}
            </div>
          </div>

          <div aria-label="Verified API Checklist" style={{ display: "grid", gap: 8 }}>
            <div style={{ fontSize: 12, fontWeight: 700, color: "var(--text-muted)", textTransform: "uppercase" }}>
              Verified Through Your Account (API-Backed)
            </div>
            {verifiedSteps.map((step) => (
              <div
                key={step.id}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 12,
                  padding: "10px 12px",
                  border: "1px solid var(--border)",
                  borderRadius: "var(--radius-sm)",
                  flexWrap: "wrap",
                }}
              >
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <StatusBadge tone={step.verified ? "success" : "warning"}>
                      {step.verified ? "Verified" : "Pending"}
                    </StatusBadge>
                    <strong>{step.title}</strong>
                  </div>
                  <div style={{ fontSize: 13, color: "var(--text-secondary)", marginTop: 4 }}>
                    {step.detail}
                  </div>
                </div>
                {step.actionTo ? (
                  <Link to={step.actionTo} className="sa-btn sa-btn-secondary sa-btn-sm">
                    {step.actionLabel}
                  </Link>
                ) : (
                  <a href={step.actionHref} className="sa-btn sa-btn-secondary sa-btn-sm">
                    {step.actionLabel}
                  </a>
                )}
              </div>
            ))}
          </div>

          <div
            aria-label="Informational Desktop Steps"
            style={{
              padding: "12px 14px",
              borderRadius: "var(--radius-sm)",
              border: "1px dashed var(--border-strong)",
              fontSize: 13,
              color: "var(--text-secondary)",
            }}
          >
            <div style={{ fontSize: 12, fontWeight: 700, color: "var(--text-muted)", textTransform: "uppercase", marginBottom: 4 }}>
              Informational Guide (Not Tracked by API)
            </div>
            <p style={{ margin: 0, lineHeight: 1.5 }}>
              <strong>Windows Desktop App &amp; Local KNN Training:</strong>{" "}
              {downloadUrl ? "Install the Windows desktop app using the download link above." : "Windows installer coming soon."} Once installed, capture hand landmark samples and train your KNN model inside the Windows application — this website manages your cloud account, gesture definitions, mappings, linked devices, and model activation.
            </p>
          </div>
        </div>
      )}
    </section>
  );
}
