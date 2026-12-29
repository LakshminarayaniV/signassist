import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { ACTION_TYPE_LABELS, signassistApi } from "../services/signassistApi";
import FeedbackBanner from "../components/FeedbackBanner";
import StatusBadge from "../components/StatusBadge";
import OnboardingChecklist from "../components/OnboardingChecklist";
import { EmptyState, ErrorState, LoadingState } from "../components/StateViews";
import { extractResults, formatDateTime } from "../utils/formatters";

export default function DashboardPage() {
  const { user, updateDisplayName } = useAuth();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [gestures, setGestures] = useState([]);
  const [mappings, setMappings] = useState([]);
  const [devices, setDevices] = useState([]);
  const [activeModel, setActiveModel] = useState(null);
  const [summary, setSummary] = useState(null);

  const [displayNameInput, setDisplayNameInput] = useState(user?.display_name || "");
  const [profileSaving, setProfileSaving] = useState(false);
  const [feedback, setFeedback] = useState({ type: "", message: "" });

  useEffect(() => {
    setDisplayNameInput(user?.display_name || "");
  }, [user?.display_name]);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [gResp, mResp, dResp] = await Promise.all([
        signassistApi.listGestures(),
        signassistApi.listMappings(),
        signassistApi.listDevices(),
      ]);
      setGestures(extractResults(gResp));
      setMappings(extractResults(mResp));
      setDevices(extractResults(dResp));

      try {
        const active = await signassistApi.getActiveModelArtifact();
        setActiveModel(active);
      } catch (activeErr) {
        if (activeErr?.status === 404) {
          setActiveModel(null);
        } else {
          throw activeErr;
        }
      }

      try {
        const dashSummary = await signassistApi.getDashboardSummary();
        setSummary(dashSummary);
      } catch {
        setSummary(null);
      }
    } catch (err) {
      setError(err?.message || "Failed to load dashboard overview.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadOverview();
  }, [loadOverview]);

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    setProfileSaving(true);
    setFeedback({ type: "", message: "" });
    try {
      await updateDisplayName(displayNameInput.trim());
      setFeedback({ type: "success", message: "Display name updated." });
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Could not update profile." });
    } finally {
      setProfileSaving(false);
    }
  };

  if (loading) {
    return <LoadingState message="Loading account overview, gestures, devices, and models..." />;
  }

  if (error) {
    return <ErrorState title="Dashboard unavailable" message={error} onRetry={loadOverview} />;
  }

  const activeDevices = devices.filter((d) => d.is_active);
  const activeMappings = mappings.filter((m) => m.is_active);
  const gestureNameById = Object.fromEntries(gestures.map((g) => [g.id, g.name]));
  const totalSamples = summary?.total_samples ?? gestures.reduce((acc, g) => acc + (g.sample_count ?? 0), 0);
  const totalActivities = summary?.total_activities ?? 0;
  const recentActivities = summary?.recent_activities ?? [];
  const activityByDay = summary?.activity_by_day ?? [];
  const maxDayCount = Math.max(1, ...activityByDay.map((d) => d.count));

  const readinessChecks = [
    user?.email_verified !== false,
    devices.length > 0,
    gestures.length > 0,
    activeMappings.length > 0,
    Boolean(activeModel),
  ];
  const readinessPct = Math.round(
    (readinessChecks.filter(Boolean).length / readinessChecks.length) * 100
  );

  return (
    <>
      <FeedbackBanner
        type={feedback.type}
        message={feedback.message}
        onDismiss={() => setFeedback({ type: "", message: "" })}
      />

      <section className="sa-welcome-banner">
        <div>
          <h2 style={{ margin: "0 0 6px", fontSize: 22 }}>
            Welcome back, {user?.display_name || user?.email?.split("@")[0] || "User"}!
          </h2>
          <p style={{ margin: 0, fontSize: 14, color: "var(--text-secondary)" }}>
            {summary?.last_sync_at
              ? `Last cloud sync: ${formatDateTime(summary.last_sync_at)}`
              : "Your gestures, mappings, models, and activity sync automatically across connected PCs."}
          </p>
        </div>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <Link to="/activities" className="sa-btn sa-btn-secondary sa-btn-sm">
            Activity History
          </Link>
          <Link to="/desktop-app" className="sa-btn sa-btn-primary sa-btn-sm">
            Download Desktop
          </Link>
        </div>
      </section>

      <section className="sa-kpi-grid" aria-label="Account summary metrics">
        <div className="sa-kpi-card">
          <div className="sa-icon-badge sa-icon-indigo" aria-hidden="true">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M12 3v9m-4-7v7m8-6v6M5 9v5a7 7 0 0 0 14 0v-3a2 2 0 0 0-4 0v2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </div>
          <div>
            <div className="sa-kpi-label">Registered Gestures</div>
            <div className="sa-kpi-value">{gestures.length}</div>
            <div className="sa-kpi-sub">{totalSamples} training samples synced</div>
          </div>
        </div>

        <div className="sa-kpi-card">
          <div className="sa-icon-badge sa-icon-sky" aria-hidden="true">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <rect x="3" y="4" width="18" height="12" rx="2" />
              <path d="M8 20h8M12 16v4" strokeLinecap="round" />
            </svg>
          </div>
          <div>
            <div className="sa-kpi-label">Connected Devices</div>
            <div className="sa-kpi-value">{activeDevices.length}</div>
            <div className="sa-kpi-sub">{devices.length} total registered</div>
          </div>
        </div>

        <div className="sa-kpi-card">
          <div className="sa-icon-badge sa-icon-emerald" aria-hidden="true">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M12 2 20 6.5v11L12 22l-8-4.5v-11L12 2Z" strokeLinejoin="round" />
              <path d="M12 22V12M20 6.5 12 12 4 6.5" strokeLinejoin="round" />
            </svg>
          </div>
          <div>
            <div className="sa-kpi-label">Active KNN Model</div>
            <div className="sa-kpi-value" style={{ fontSize: 18 }}>
              {activeModel ? activeModel.pipeline_version : "None active"}
            </div>
            <div className="sa-kpi-sub">
              {activeModel
                ? `${activeModel.n_classes} classes · ${activeModel.n_samples} samples`
                : "Validate & activate a trained model"}
            </div>
          </div>
        </div>

        <div className="sa-kpi-card">
          <div className="sa-icon-badge sa-icon-amber" aria-hidden="true">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="12" cy="12" r="9" />
              <path d="M12 7v5l3 2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </div>
          <div>
            <div className="sa-kpi-label">Synced Activities</div>
            <div className="sa-kpi-value">{totalActivities}</div>
            <div className="sa-kpi-sub">
              {summary?.last_activity
                ? `Last: ${summary.last_activity.gesture_name || summary.last_activity.activity_type}`
                : "No activity recorded yet"}
            </div>
          </div>
        </div>

        <div className="sa-kpi-card">
          <div className="sa-icon-badge sa-icon-violet" aria-hidden="true">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </div>
          <div>
            <div className="sa-kpi-label">Active Mappings</div>
            <div className="sa-kpi-value">{activeMappings.length}</div>
            <div className="sa-kpi-sub">{mappings.length} total configured</div>
          </div>
        </div>
      </section>

      <div className="sa-two-col">
        <section className="sa-card" aria-label="7-Day Activity Summary">
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">7-Day Activity Trend</h2>
              <p className="sa-card-subtitle">Synchronized gesture &amp; action events per day</p>
            </div>
            <Link to="/activities" className="sa-btn sa-btn-secondary sa-btn-sm">
              View All
            </Link>
          </div>
          {activityByDay.length === 0 ? (
            <EmptyState
              title="No activity chart data yet"
              message="Use SignAssist on your PC to generate synchronized activity trends."
            />
          ) : (
            <div className="sa-bar-chart" role="img" aria-label="7-day activity bar chart">
              {activityByDay.map((day) => {
                const heightPct = Math.max(8, Math.round((day.count / maxDayCount) * 100));
                return (
                  <div key={day.date} className="sa-bar-col">
                    <span className="sa-bar-count">{day.count}</span>
                    <div className="sa-bar-track">
                      <div className="sa-bar-fill" style={{ height: `${heightPct}%` }} />
                    </div>
                    <span className="sa-bar-label">{day.date.slice(5)}</span>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        <section className="sa-card" aria-label="Your Sync Progress">
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">Your Progress</h2>
              <p className="sa-card-subtitle">Cloud ecosystem readiness across devices</p>
            </div>
            <StatusBadge tone={readinessPct === 100 ? "success" : "brand"}>
              {readinessPct === 100 ? "Complete" : "In Progress"}
            </StatusBadge>
          </div>
          <div className="sa-progress-ring-wrap">
            <div
              className="sa-progress-ring"
              style={{
                background: `conic-gradient(var(--brand) ${readinessPct * 3.6}deg, var(--bg-subtle) 0deg)`,
              }}
              aria-label={`Sync readiness ${readinessPct}%`}
            >
              <div className="sa-progress-ring-inner">{readinessPct}%</div>
            </div>
            <div style={{ fontSize: 13, color: "var(--text-secondary)", textAlign: "center" }}>
              {readinessChecks.filter(Boolean).length} of {readinessChecks.length} cloud milestones ready
            </div>
          </div>
        </section>
      </div>

        <section className="sa-card" aria-label="Recent Activity Timeline" style={{ marginBottom: 20 }}>
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">Recent Activity</h2>
              <p className="sa-card-subtitle">Latest synchronized events across your devices</p>
            </div>
            <Link to="/activities" className="sa-btn sa-btn-secondary sa-btn-sm">
              View all →
            </Link>
          </div>
          {recentActivities.length === 0 ? (
            <EmptyState
              title="No recent activity"
              message="Recognized gestures and actions from your desktop app will appear here."
            />
          ) : (
            <ul className="sa-timeline">
              {recentActivities.map((act) => (
                <li key={act.event_uuid} className="sa-timeline-item">
                  <div className="sa-timeline-dot" />
                  <div style={{ flex: 1 }}>
                    <div style={{ fontWeight: 600, fontSize: 14 }}>
                      {act.gesture_name || act.activity_type}
                    </div>
                    <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      {act.action_description || act.action_type || act.activity_type} ·{" "}
                      {act.device_name || "Desktop"}
                    </div>
                  </div>
                  <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    {formatDateTime(act.local_event_timestamp)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

      <OnboardingChecklist
        user={user}
        devices={devices}
        gestures={gestures}
        mappings={mappings}
        activeModel={activeModel}
      />



      <div className="sa-two-col">
        <section className="sa-card" aria-label="Registered Gestures and Mappings">
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">Gestures & Action Mappings</h2>
              <p className="sa-card-subtitle">Recent cloud gestures and active shortcuts</p>
            </div>
            <Link to="/gestures" className="sa-btn sa-btn-secondary sa-btn-sm">
              Manage Gestures
            </Link>
          </div>

          {gestures.length === 0 ? (
            <EmptyState
              title="No gestures synced yet"
              message="Create a gesture here or record samples in the SignAssist desktop app."
              action={
                <Link to="/gestures" className="sa-btn sa-btn-primary sa-btn-sm">
                  Add First Gesture
                </Link>
              }
            />
          ) : (
            <div className="sa-table-wrap">
              <table className="sa-table">
                <thead>
                  <tr>
                    <th>Gesture</th>
                    <th>Samples</th>
                    <th>Active Action</th>
                  </tr>
                </thead>
                <tbody>
                  {gestures.slice(0, 6).map((g) => {
                    const activeMap = mappings.find(
                      (m) => m.gesture_id === g.id && m.is_active
                    );
                    return (
                      <tr key={g.id}>
                        <td>
                          <strong>{g.name}</strong>
                        </td>
                        <td>{g.sample_count ?? 0}</td>
                        <td>
                          {activeMap ? (
                            <span>
                              {ACTION_TYPE_LABELS[activeMap.action_type] ||
                                activeMap.action_type}
                              {activeMap.action_param ? ` (${activeMap.action_param})` : ""}
                            </span>
                          ) : (
                            <span style={{ color: "var(--text-muted)" }}>
                              {mappings.some((m) => gestureNameById[m.gesture_id] === g.name)
                                ? "Inactive"
                                : "Unmapped"}
                            </span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="sa-card" aria-label="Connected Devices">
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">Connected Devices</h2>
              <p className="sa-card-subtitle">Sync endpoints linked to your account</p>
            </div>
            <Link to="/devices" className="sa-btn sa-btn-secondary sa-btn-sm">
              Manage Devices
            </Link>
          </div>

          {devices.length === 0 ? (
            <EmptyState
              title="No devices connected"
              message="Link your Windows desktop client in Settings → Cloud Sync to appear here."
              action={
                <Link to="/get-started" className="sa-btn sa-btn-secondary sa-btn-sm">
                  View Setup Guide
                </Link>
              }
            />
          ) : (
            <div className="sa-table-wrap">
              <table className="sa-table">
                <thead>
                  <tr>
                    <th>Device</th>
                    <th>Status</th>
                    <th>Last Sync Heartbeat</th>
                  </tr>
                </thead>
                <tbody>
                  {devices.slice(0, 6).map((dev) => (
                    <tr key={dev.id}>
                      <td>
                        <strong>{dev.device_name}</strong>
                        <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                          {dev.device_type} · Key v{dev.key_version}
                        </div>
                      </td>
                      <td>
                        <StatusBadge tone={dev.is_active ? "success" : "danger"}>
                          {dev.is_active ? "Active" : "Revoked"}
                        </StatusBadge>
                      </td>
                      <td>{formatDateTime(dev.last_seen_at, "Never synced")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </>
  );
}
