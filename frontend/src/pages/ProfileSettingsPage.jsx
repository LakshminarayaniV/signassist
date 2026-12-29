import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { signassistApi } from "../services/signassistApi";
import FeedbackBanner from "../components/FeedbackBanner";
import StatusBadge from "../components/StatusBadge";
import { formatDateTime } from "../utils/formatters";

export default function ProfileSettingsPage() {
  const { user, updateDisplayName, logout } = useAuth();
  const [displayName, setDisplayName] = useState(user?.display_name || "");
  const [profileSaving, setProfileSaving] = useState(false);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordSaving, setPasswordSaving] = useState(false);

  const [deletePassword, setDeletePassword] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [feedback, setFeedback] = useState({ type: "", message: "" });

  const [settingsVersion, setSettingsVersion] = useState(1);
  const [predictionThreshold, setPredictionThreshold] = useState("0.75");
  const [theme, setTheme] = useState("light");
  const [notificationsEnabled, setNotificationsEnabled] = useState(true);
  const [settingsLoading, setSettingsLoading] = useState(true);
  const [settingsSaving, setSettingsSaving] = useState(false);

  useEffect(() => {
    setDisplayName(user?.display_name || "");
  }, [user?.display_name]);

  useEffect(() => {
    let active = true;
    if (typeof signassistApi.getSettings !== "function") {
      setSettingsLoading(false);
      return;
    }
    (async () => {
      try {
        const data = await signassistApi.getSettings();
        if (!active || !data) return;
        setSettingsVersion(data.version || 1);
        if (data.recognition_settings?.prediction_threshold !== undefined) {
          setPredictionThreshold(String(data.recognition_settings.prediction_threshold));
        }
        if (data.preferences?.notifications_enabled !== undefined) {
          setNotificationsEnabled(Boolean(data.preferences.notifications_enabled));
        }
        if (data.theme) setTheme(data.theme);
      } catch {
        // Keep defaults if settings endpoint is mocked/unavailable
      } finally {
        if (active) setSettingsLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const handleSaveSyncedSettings = async (e) => {
    e.preventDefault();
    setSettingsSaving(true);
    setFeedback({ type: "", message: "" });
    try {
      const updated = await signassistApi.updateSettings({
        recognition_settings: { prediction_threshold: Number(predictionThreshold) || 0.75 },
        preferences: { notifications_enabled: notificationsEnabled },
        theme,
        version: settingsVersion,
      });
      if (updated?.version) setSettingsVersion(updated.version);
      setFeedback({ type: "success", message: "Synced recognition settings saved." });
    } catch (err) {
      if (err?.status === 409) {
        setFeedback({
          type: "error",
          message: "Settings were updated on another device (409 Conflict). Reloading latest values.",
        });
      } else {
        setFeedback({ type: "error", message: err?.message || "Failed to save synced settings." });
      }
    } finally {
      setSettingsSaving(false);
    }
  };

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    setProfileSaving(true);
    setFeedback({ type: "", message: "" });
    try {
      await updateDisplayName(displayName.trim());
      setFeedback({ type: "success", message: "Profile details updated." });
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Failed to update profile." });
    } finally {
      setProfileSaving(false);
    }
  };

  const handleChangePassword = async (e) => {
    e.preventDefault();
    if (newPassword !== confirmPassword) {
      setFeedback({ type: "error", message: "New password and confirmation do not match." });
      return;
    }
    setPasswordSaving(true);
    setFeedback({ type: "", message: "" });
    try {
      const resp = await signassistApi.changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setFeedback({
        type: "success",
        message: resp?.detail || "Password changed successfully.",
      });
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Could not change password." });
    } finally {
      setPasswordSaving(false);
    }
  };

  const handleDeleteAccount = async (e) => {
    e.preventDefault();
    if (!deletePassword) {
      setFeedback({ type: "error", message: "Enter your password to confirm account deactivation." });
      return;
    }
    setDeleting(true);
    setFeedback({ type: "", message: "" });
    try {
      await signassistApi.deleteAccount(deletePassword);
      await logout();
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Could not deactivate account." });
      setDeleting(false);
    }
  };

  return (
    <div style={{ display: "grid", gap: 20, maxWidth: 820 }}>
      <div className="sa-page-header">
        <div>
          <h1 className="sa-page-title">Profile &amp; Settings</h1>
          <p className="sa-page-subtitle">
            Manage your SignAssist identity, security credentials, and active session.
          </p>
        </div>
      </div>

      <FeedbackBanner
        type={feedback.type}
        message={feedback.message}
        onDismiss={() => setFeedback({ type: "", message: "" })}
      />

      <section className="sa-card" style={{ padding: 24 }}>
        <div className="sa-page-header" style={{ marginBottom: 16 }}>
          <h2 className="sa-card-title" style={{ margin: 0 }}>Account Information</h2>
          <StatusBadge
            status={user?.email_verified ? "Email Verified" : "Pending Verification"}
            variant={user?.email_verified ? "success" : "warning"}
          />
        </div>
        <form onSubmit={handleSaveProfile} style={{ display: "grid", gap: 14 }}>
          <div>
            <label className="sa-label" htmlFor="prof-email">Email Address</label>
            <input
              id="prof-email"
              type="email"
              className="sa-input"
              value={user?.email || ""}
              disabled
            />
          </div>
          <div>
            <label className="sa-label" htmlFor="prof-name">Display Name</label>
            <input
              id="prof-name"
              type="text"
              className="sa-input"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="Your full name"
            />
          </div>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Member since: {formatDateTime(user?.date_joined)}
          </div>
          <div>
            <button type="submit" className="sa-btn sa-btn-primary" disabled={profileSaving}>
              {profileSaving ? "Saving..." : "Save Profile"}
            </button>
          </div>
        </form>
      </section>

      <section className="sa-card" style={{ padding: 24 }}>
        <h2 className="sa-card-title" style={{ margin: "0 0 16px" }}>Change Password</h2>
        <form onSubmit={handleChangePassword} style={{ display: "grid", gap: 14 }}>
          <div>
            <label className="sa-label" htmlFor="pw-current">Current Password</label>
            <input
              id="pw-current"
              type="password"
              className="sa-input"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              required
            />
          </div>
          <div>
            <label className="sa-label" htmlFor="pw-new">New Password</label>
            <input
              id="pw-new"
              type="password"
              className="sa-input"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              minLength={8}
              required
            />
          </div>
          <div>
            <label className="sa-label" htmlFor="pw-confirm">Confirm New Password</label>
            <input
              id="pw-confirm"
              type="password"
              className="sa-input"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              minLength={8}
              required
            />
          </div>
          <div>
            <button type="submit" className="sa-btn sa-btn-primary" disabled={passwordSaving}>
              {passwordSaving ? "Updating..." : "Update Password"}
            </button>
          </div>
        </form>
      </section>

      <section className="sa-card" style={{ padding: 24 }}>
        <h2 className="sa-card-title" style={{ margin: "0 0 8px" }}>Session Management</h2>
        <p style={{ margin: "0 0 14px", fontSize: 14, color: "var(--text-secondary)" }}>
          Sign out of this browser session and blacklist the active refresh token.
        </p>
        <button type="button" className="sa-btn sa-btn-secondary" onClick={logout}>
          Sign Out of This Session
        </button>
      </section>

      <section className="sa-card" style={{ padding: 24 }}>
        <h2 className="sa-card-title" style={{ margin: "0 0 16px" }}>
          Synced Recognition &amp; App Settings
        </h2>
        {settingsLoading ? (
          <p style={{ color: "var(--text-secondary)", fontSize: 14 }}>Loading synced settings...</p>
        ) : (
          <form onSubmit={handleSaveSyncedSettings} style={{ display: "grid", gap: 14 }}>
            <div>
              <label className="sa-label" htmlFor="prof-threshold">
                Prediction Confidence Threshold
              </label>
              <input
                id="prof-threshold"
                className="sa-input"
                type="number"
                step="0.05"
                min="0.1"
                max="1.0"
                value={predictionThreshold}
                onChange={(e) => setPredictionThreshold(e.target.value)}
              />
            </div>
            <div>
              <label className="sa-label" htmlFor="prof-theme">
                Theme
              </label>
              <select
                id="prof-theme"
                className="sa-input"
                value={theme}
                onChange={(e) => setTheme(e.target.value)}
              >
                <option value="light">Light</option>
                <option value="dark">Dark</option>
                <option value="system">System</option>
              </select>
            </div>
            <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 14 }}>
              <input
                type="checkbox"
                checked={notificationsEnabled}
                onChange={(e) => setNotificationsEnabled(e.target.checked)}
              />
              Enable sync &amp; desktop notifications
            </label>
            <div>
              <button type="submit" className="sa-btn sa-btn-primary" disabled={settingsSaving}>
                {settingsSaving ? "Saving..." : "Save Synced Settings"}
              </button>
            </div>
          </form>
        )}
      </section>

      <section className="sa-card" style={{ padding: 24, borderColor: "var(--danger-soft)" }}>
        <h2 className="sa-card-title" style={{ margin: "0 0 8px", color: "var(--danger)" }}>
          Deactivate Account
        </h2>
        <p style={{ margin: "0 0 14px", fontSize: 14, color: "var(--text-secondary)" }}>
          Deactivating your account revokes all connected desktop devices and active sessions.
        </p>
        <form onSubmit={handleDeleteAccount} style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
          <input
            type="password"
            className="sa-input"
            style={{ maxWidth: 280 }}
            placeholder="Confirm password to deactivate"
            value={deletePassword}
            onChange={(e) => setDeletePassword(e.target.value)}
          />
          <button type="submit" className="sa-btn sa-btn-danger" disabled={deleting}>
            {deleting ? "Deactivating..." : "Deactivate Account"}
          </button>
        </form>
      </section>
    </div>
  );
}
