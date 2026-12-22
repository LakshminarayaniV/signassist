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

  const [displayNameInput, setDisplayNameInput] = useState(user?.display_name || "");
  const [profileSaving, setProfileSaving] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmNewPassword, setConfirmNewPassword] = useState("");
  const [passwordSaving, setPasswordSaving] = useState(false);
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

  const handleChangePassword = async (e) => {
    e.preventDefault();
    setFeedback({ type: "", message: "" });
    if (!currentPassword || !newPassword) {
      setFeedback({ type: "error", message: "Please enter both your current and new password." });
      return;
    }
    if (newPassword.length < 8) {
      setFeedback({ type: "error", message: "New password must be at least 8 characters." });
      return;
    }
    if (newPassword !== confirmNewPassword) {
      setFeedback({ type: "error", message: "New passwords do not match." });
      return;
    }
    setPasswordSaving(true);
    try {
      const resp = await signassistApi.changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmNewPassword("");
      setFeedback({
        type: "success",
        message: resp?.detail || "Password changed successfully. Other sessions were invalidated.",
      });
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Could not change password." });
    } finally {
      setPasswordSaving(false);
    }
  };

  if (loading) {
    return <LoadingState message="Loading account overview, gestures, devices, and models..." />;
  }

  if (error) {
    return <ErrorState title="Dashboard unavailable" message={error} onRetry={loadOverview} />;
  }

  const activeDevices = devices.filter((d) => d.is_active);
  const onlineDevices = devices.filter((d) => d.connection_status === "online");
  const activeMappings = mappings.filter((m) => m.is_active);
  const gestureNameById = Object.fromEntries(gestures.map((g) => [g.id, g.name]));

  return (
    <>
      <FeedbackBanner
        type={feedback.type}
        message={feedback.message}
        onDismiss={() => setFeedback({ type: "", message: "" })}
      />

      <section className="sa-stats-grid" aria-label="Account summary metrics">
        <div className="sa-stat-card">
          <div className="sa-stat-label">Registered Gestures</div>
          <div className="sa-stat-value">{gestures.length}</div>
          <div className="sa-stat-hint">Synced across linked devices</div>
        </div>
        <div className="sa-stat-card">
          <div className="sa-stat-label">Active Mappings</div>
          <div className="sa-stat-value">{activeMappings.length}</div>
          <div className="sa-stat-hint">{mappings.length} total configured</div>
        </div>
        <div className="sa-stat-card">
          <div className="sa-stat-label">Connected Devices</div>
          <div className="sa-stat-value">{activeDevices.length}</div>
          <div className="sa-stat-hint">
            {onlineDevices.length > 0
              ? `${onlineDevices.length} online now · ${devices.length} total`
              : `${devices.length} total registered`}
          </div>
        </div>
        <div className="sa-stat-card">
          <div className="sa-stat-label">Active KNN Model</div>
          <div className="sa-stat-value" style={{ fontSize: 18, marginTop: 10 }}>
            {activeModel ? activeModel.pipeline_version : "None active"}
          </div>
          <div className="sa-stat-hint">
            {activeModel
              ? `${activeModel.n_classes} classes · ${activeModel.n_samples} samples`
              : "Validate & activate a trained model"}
          </div>
        </div>
      </section>

      <OnboardingChecklist
        user={user}
        devices={devices}
        gestures={gestures}
        mappings={mappings}
        activeModel={activeModel}
      />

      <section id="cloud-profile" className="sa-card" aria-label="Account Profile">
        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">Cloud Profile</h2>
            <p className="sa-card-subtitle">
              Signed in as <strong>{user?.email}</strong> · Joined{" "}
              {formatDateTime(user?.date_joined)}
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <StatusBadge tone={user?.email_verified === false ? "warning" : "success"}>
              {user?.email_verified === false ? "Unverified Email" : "Email Verified"}
            </StatusBadge>
            <StatusBadge tone="brand">Active Session</StatusBadge>
          </div>
        </div>
        <form onSubmit={handleSaveProfile} className="sa-form-grid">
          <div className="sa-field">
            <label htmlFor="profile-display-name" className="sa-label">
              Display Name
            </label>
            <input
              id="profile-display-name"
              type="text"
              className="sa-input"
              value={displayNameInput}
              onChange={(e) => setDisplayNameInput(e.target.value)}
              placeholder="Your display name"
              disabled={profileSaving}
            />
          </div>
          <div>
            <button
              type="submit"
              className="sa-btn sa-btn-primary"
              disabled={profileSaving}
            >
              {profileSaving ? "Saving..." : "Save Name"}
            </button>
          </div>
        </form>
      </section>

      <section id="account-security" className="sa-card" aria-label="Password and Security">
        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">Password &amp; Security</h2>
            <p className="sa-card-subtitle">
              Changing your password invalidates refresh tokens on all other devices.
            </p>
          </div>
        </div>
        <form onSubmit={handleChangePassword} className="sa-form-grid">
          <div className="sa-field">
            <label htmlFor="sec-current-password" className="sa-label">
              Current Password
            </label>
            <input
              id="sec-current-password"
              type="password"
              className="sa-input"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              autoComplete="current-password"
              disabled={passwordSaving}
            />
          </div>
          <div className="sa-field">
            <label htmlFor="sec-new-password" className="sa-label">
              New Password
            </label>
            <input
              id="sec-new-password"
              type="password"
              className="sa-input"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              autoComplete="new-password"
              placeholder="At least 8 characters"
              disabled={passwordSaving}
            />
          </div>
          <div className="sa-field">
            <label htmlFor="sec-confirm-password" className="sa-label">
              Confirm New Password
            </label>
            <input
              id="sec-confirm-password"
              type="password"
              className="sa-input"
              value={confirmNewPassword}
              onChange={(e) => setConfirmNewPassword(e.target.value)}
              autoComplete="new-password"
              disabled={passwordSaving}
            />
          </div>
          <div>
            <button
              type="submit"
              className="sa-btn sa-btn-secondary"
              disabled={passwordSaving}
            >
              {passwordSaving ? "Updating..." : "Change Password"}
            </button>
          </div>
        </form>
      </section>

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
