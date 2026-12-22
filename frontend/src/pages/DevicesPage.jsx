import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { signassistApi } from "../services/signassistApi";
import ConfirmModal from "../components/ConfirmModal";
import FeedbackBanner from "../components/FeedbackBanner";
import StatusBadge from "../components/StatusBadge";
import { EmptyState, ErrorState, LoadingState } from "../components/StateViews";
import { extractResults, formatDateTime } from "../utils/formatters";

export default function DevicesPage() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [devices, setDevices] = useState([]);
  const [feedback, setFeedback] = useState({ type: "", message: "" });
  const [busy, setBusy] = useState(false);

  const [renamingId, setRenamingId] = useState(null);
  const [renameValue, setRenameValue] = useState("");
  const [pendingRevoke, setPendingRevoke] = useState(null);

  const loadDevices = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
    }
    setError("");
    try {
      const resp = await signassistApi.listDevices();
      setDevices(extractResults(resp));
    } catch (err) {
      setError(err?.message || "Failed to load devices.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDevices();
  }, [loadDevices]);

  const handleRenameSubmit = async (e, deviceId) => {
    e.preventDefault();
    const cleaned = renameValue.trim();
    if (!cleaned) {
      setFeedback({ type: "error", message: "Device name cannot be empty." });
      return;
    }
    setBusy(true);
    setFeedback({ type: "", message: "" });
    try {
      await signassistApi.updateDevice(deviceId, { device_name: cleaned });
      setRenamingId(null);
      setRenameValue("");
      setFeedback({ type: "success", message: `Renamed device to "${cleaned}".` });
      await loadDevices(true);
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Could not rename device." });
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmRevoke = async () => {
    if (!pendingRevoke) return;
    setBusy(true);
    setFeedback({ type: "", message: "" });
    try {
      await signassistApi.revokeDevice(pendingRevoke.id);
      setFeedback({
        type: "success",
        message: `Revoked access for "${pendingRevoke.device_name}".`,
      });
      setPendingRevoke(null);
      await loadDevices(true);
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Could not revoke device." });
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return <LoadingState message="Loading linked devices..." />;
  }

  if (error) {
    return <ErrorState title="Could not load devices" message={error} onRetry={() => loadDevices(false)} />;
  }

  return (
    <>
      <div className="sa-page-header">
        <div>
          <h2 className="sa-card-title" style={{ fontSize: 20 }}>Device Management</h2>
          <p className="sa-page-subtitle">
            Manage linked Windows installations, HMAC credentials, and sync cursors.
          </p>
        </div>
      </div>

      <FeedbackBanner
        type={feedback.type}
        message={feedback.message}
        onDismiss={() => setFeedback({ type: "", message: "" })}
      />

      <section className="sa-card" aria-label="Linked Devices">
        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">Linked Devices ({devices.length})</h2>
            <p className="sa-card-subtitle">
              Monitor sync activity and revoke lost or untrusted desktop installations.
            </p>
          </div>
          <button
            type="button"
            className="sa-btn sa-btn-secondary sa-btn-sm"
            onClick={() => loadDevices(false)}
            disabled={busy}
          >
            Refresh
          </button>
        </div>

        {devices.length === 0 ? (
          <EmptyState
            title="No devices registered"
            message="Open SignAssist on Windows and sign in under Settings → Cloud Sync to link a device."
            action={
              <Link to="/get-started" className="sa-btn sa-btn-primary sa-btn-sm">
                View Desktop Linking Guide
              </Link>
            }
          />
        ) : (
          <div className="sa-table-wrap">
            <table className="sa-table">
              <thead>
                <tr>
                  <th>Device Name</th>
                  <th>Type / OS</th>
                  <th>Key Version</th>
                  <th>Last Sync Heartbeat</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {devices.map((dev) => (
                  <tr key={dev.id}>
                    <td>
                      {renamingId === dev.id ? (
                        <form
                          onSubmit={(e) => handleRenameSubmit(e, dev.id)}
                          style={{ display: "flex", gap: 6, alignItems: "center" }}
                        >
                          <input
                            type="text"
                            className="sa-input"
                            style={{ minWidth: 150 }}
                            value={renameValue}
                            onChange={(e) => setRenameValue(e.target.value)}
                            aria-label="New device name"
                            disabled={busy}
                          />
                          <button
                            type="submit"
                            className="sa-btn sa-btn-primary sa-btn-sm"
                            disabled={busy}
                          >
                            Save
                          </button>
                          <button
                            type="button"
                            className="sa-btn sa-btn-secondary sa-btn-sm"
                            disabled={busy}
                            onClick={() => setRenamingId(null)}
                          >
                            Cancel
                          </button>
                        </form>
                      ) : (
                        <>
                          <strong>{dev.device_name}</strong>
                          <div className="sa-mono" style={{ color: "var(--text-muted)" }}>
                            {String(dev.id).slice(0, 12)}…
                          </div>
                        </>
                      )}
                    </td>
                    <td>
                      <div>{dev.device_type}</div>
                      <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                        {dev.os_info || "—"}
                      </div>
                    </td>
                    <td>
                      v{dev.key_version} ({dev.master_key_version || "v1"})
                    </td>
                    <td>
                      <div>{formatDateTime(dev.last_seen_at, "Never seen")}</div>
                      <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                        Last pull: {formatDateTime(dev.last_sync_pull_at, "Never synced")}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                        Registered {formatDateTime(dev.registered_at)}
                      </div>
                    </td>
                    <td>
                      {(() => {
                        if (!dev.is_active || dev.connection_status === "revoked") {
                          return <StatusBadge tone="danger">Revoked</StatusBadge>;
                        }
                        if (dev.connection_status === "online") {
                          return <StatusBadge tone="success">Online</StatusBadge>;
                        }
                        if (dev.connection_status === "idle") {
                          return <StatusBadge tone="warning">Idle</StatusBadge>;
                        }
                        return <StatusBadge tone="neutral">Offline</StatusBadge>;
                      })()}
                      {dev.requires_full_resync && (
                        <div style={{ marginTop: 4 }}>
                          <StatusBadge tone="warning">Resync Pending</StatusBadge>
                        </div>
                      )}
                    </td>
                    <td>
                      <div className="sa-actions-cell">
                        {dev.is_active ? (
                          <>
                            <button
                              type="button"
                              className="sa-btn sa-btn-secondary sa-btn-sm"
                              disabled={busy}
                              onClick={() => {
                                setRenamingId(dev.id);
                                setRenameValue(dev.device_name);
                              }}
                            >
                              Rename
                            </button>
                            <button
                              type="button"
                              className="sa-btn sa-btn-danger sa-btn-sm"
                              disabled={busy}
                              onClick={() => setPendingRevoke(dev)}
                            >
                              Revoke
                            </button>
                          </>
                        ) : (
                          <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                            Access disabled
                          </span>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ConfirmModal
        open={Boolean(pendingRevoke)}
        title="Revoke Device Access?"
        message={
          pendingRevoke
            ? `Revoke cloud sync access for "${pendingRevoke.device_name}"? That device will be blocked from pushing, pulling, or downloading models until re-linked.`
            : ""
        }
        confirmLabel="Revoke Device"
        danger
        busy={busy}
        onCancel={() => setPendingRevoke(null)}
        onConfirm={handleConfirmRevoke}
      />
    </>
  );
}
