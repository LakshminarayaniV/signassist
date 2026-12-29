import React, { useCallback, useEffect, useState } from "react";
import { signassistApi } from "../services/signassistApi";
import StatusBadge from "../components/StatusBadge";
import { EmptyState, ErrorState, LoadingState } from "../components/StateViews";
import { extractResults, formatDateTime } from "../utils/formatters";

const ACTIVITY_TYPE_LABELS = {
  gesture_recognized: "Gesture Recognized",
  action_executed: "Action Executed",
  gesture_registered: "Gesture Registered",
  model_trained: "Model Trained",
  sync_completed: "Cloud Sync",
  session_started: "Session Started",
  session_stopped: "Session Stopped",
  device_connected: "Device Connected",
};

function escapeCsv(val) {
  const s = String(val ?? "");
  if (/[",\n]/.test(s)) {
    return `"${s.replace(/"/g, '""')}"`;
  }
  return s;
}

export default function ActivityHistoryPage() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [activities, setActivities] = useState([]);
  const [totalCount, setTotalCount] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrev, setHasPrev] = useState(false);
  const [devices, setDevices] = useState([]);

  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [deviceFilter, setDeviceFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [selectedEvent, setSelectedEvent] = useState(null);

  const loadDevices = useCallback(async () => {
    try {
      const resp = await signassistApi.listDevices(1);
      setDevices(extractResults(resp));
    } catch {
      // Non-fatal: device filter remains optional
    }
  }, []);

  const loadActivities = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const resp = await signassistApi.listActivities({
        page,
        pageSize: 20,
        search: search.trim(),
        device: deviceFilter,
        activityType: typeFilter,
        dateFrom,
        dateTo,
      });
      setActivities(extractResults(resp));
      setTotalCount(resp?.count ?? 0);
      setHasNext(Boolean(resp?.next));
      setHasPrev(Boolean(resp?.previous));
    } catch (err) {
      setError(err?.message || "Failed to load activity history.");
    } finally {
      setLoading(false);
    }
  }, [page, search, deviceFilter, typeFilter, dateFrom, dateTo]);

  useEffect(() => {
    loadDevices();
  }, [loadDevices]);

  useEffect(() => {
    loadActivities();
  }, [loadActivities]);

  const handleFilterChange = (setter) => (e) => {
    setter(e.target.value);
    setPage(1);
  };

  const handleResetFilters = () => {
    setSearch("");
    setDeviceFilter("");
    setTypeFilter("");
    setDateFrom("");
    setDateTo("");
    setPage(1);
  };

  const handleExportCsv = () => {
    const headers = [
      "Timestamp",
      "Activity Type",
      "Gesture",
      "Action Type",
      "Description",
      "Device",
      "Confidence",
      "Event UUID",
    ];
    const rows = activities.map((a) => [
      a.local_event_timestamp || a.server_created_at,
      a.activity_type,
      a.gesture_name,
      a.action_type,
      a.action_description,
      a.device_name,
      a.confidence != null ? `${Math.round(a.confidence * 100)}%` : "",
      a.event_uuid,
    ]);
    const csv = [headers, ...rows].map((r) => r.map(escapeCsv).join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `signassist-activity-page-${page}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div style={{ display: "grid", gap: 20 }}>
      <div className="sa-page-header">
        <div>
          <h1 className="sa-page-title">Activity History</h1>
          <p className="sa-page-subtitle">
            Cross-device synchronized gesture recognitions, system actions, and sync events ({totalCount} total).
          </p>
        </div>
        <div style={{ display: "flex", gap: 10 }}>
          <button
            type="button"
            className="sa-btn sa-btn-secondary"
            onClick={handleExportCsv}
            disabled={activities.length === 0}
          >
            Export CSV
          </button>
          <button type="button" className="sa-btn sa-btn-primary" onClick={loadActivities}>
            Refresh
          </button>
        </div>
      </div>

      <section className="sa-card" style={{ padding: 16 }}>
        <div className="sa-filter-grid">
          <div>
            <label className="sa-label" htmlFor="act-search">Search</label>
            <input
              id="act-search"
              type="search"
              className="sa-input"
              placeholder="Gesture, action, or device..."
              value={search}
              onChange={handleFilterChange(setSearch)}
            />
          </div>
          <div>
            <label className="sa-label" htmlFor="act-device">Device</label>
            <select
              id="act-device"
              className="sa-input"
              value={deviceFilter}
              onChange={handleFilterChange(setDeviceFilter)}
            >
              <option value="">All devices</option>
              {devices.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.device_name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="sa-label" htmlFor="act-type">Activity Type</label>
            <select
              id="act-type"
              className="sa-input"
              value={typeFilter}
              onChange={handleFilterChange(setTypeFilter)}
            >
              <option value="">All types</option>
              {Object.entries(ACTIVITY_TYPE_LABELS).map(([val, label]) => (
                <option key={val} value={val}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="sa-label" htmlFor="act-from">From Date</label>
            <input
              id="act-from"
              type="date"
              className="sa-input"
              value={dateFrom}
              onChange={handleFilterChange(setDateFrom)}
            />
          </div>
          <div>
            <label className="sa-label" htmlFor="act-to">To Date</label>
            <input
              id="act-to"
              type="date"
              className="sa-input"
              value={dateTo}
              onChange={handleFilterChange(setDateTo)}
            />
          </div>
          <div style={{ display: "flex", alignItems: "flex-end" }}>
            <button type="button" className="sa-btn sa-btn-secondary" onClick={handleResetFilters}>
              Clear Filters
            </button>
          </div>
        </div>
      </section>

      {loading ? (
        <LoadingState message="Loading synchronized activity history..." />
      ) : error ? (
        <ErrorState title="Could not load activity history" message={error} onRetry={loadActivities} />
      ) : activities.length === 0 ? (
        <EmptyState
          title="No synchronized activities yet"
          message="Run SignAssist on your connected Windows PC and perform gestures to see real-time cloud activity here."
        />
      ) : (
        <section className="sa-card" style={{ overflowX: "auto" }}>
          <table className="sa-table">
            <thead>
              <tr>
                <th>Time</th>
                <th>Type</th>
                <th>Gesture</th>
                <th>Action</th>
                <th>Device</th>
                <th>Confidence</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {activities.map((item) => (
                <tr key={item.event_uuid}>
                  <td>{formatDateTime(item.local_event_timestamp || item.server_created_at)}</td>
                  <td>
                    <StatusBadge
                      status={ACTIVITY_TYPE_LABELS[item.activity_type] || item.activity_type}
                      variant="brand"
                    />
                  </td>
                  <td>
                    <strong>{item.gesture_name || "—"}</strong>
                  </td>
                  <td>{item.action_description || item.action_type || "—"}</td>
                  <td>{item.device_name || "Unknown device"}</td>
                  <td>
                    {item.confidence != null ? `${Math.round(item.confidence * 100)}%` : "—"}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="sa-btn sa-btn-secondary sa-btn-sm"
                      onClick={() => setSelectedEvent(item)}
                    >
                      Inspect
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className="sa-pagination">
            <span style={{ fontSize: 13, color: "var(--text-muted)" }}>
              Page {page} · {totalCount} total events
            </span>
            <div style={{ display: "flex", gap: 8 }}>
              <button
                type="button"
                className="sa-btn sa-btn-secondary sa-btn-sm"
                disabled={!hasPrev}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                Previous
              </button>
              <button
                type="button"
                className="sa-btn sa-btn-secondary sa-btn-sm"
                disabled={!hasNext}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </button>
            </div>
          </div>
        </section>
      )}

      {selectedEvent && (
        <div className="sa-modal-backdrop" role="dialog" aria-modal="true" aria-label="Activity details">
          <div className="sa-modal-card">
            <div className="sa-page-header" style={{ marginBottom: 12 }}>
              <h2 className="sa-card-title" style={{ margin: 0 }}>Activity Event Details</h2>
              <button
                type="button"
                className="sa-btn sa-btn-secondary sa-btn-sm"
                onClick={() => setSelectedEvent(null)}
              >
                Close
              </button>
            </div>
            <dl className="sa-detail-list">
              <div><dt>Event UUID</dt><dd><code>{selectedEvent.event_uuid}</code></dd></div>
              <div><dt>Activity Type</dt><dd>{ACTIVITY_TYPE_LABELS[selectedEvent.activity_type] || selectedEvent.activity_type}</dd></div>
              <div><dt>Gesture</dt><dd>{selectedEvent.gesture_name || "—"}</dd></div>
              <div><dt>Action</dt><dd>{selectedEvent.action_description || selectedEvent.action_type || "—"}</dd></div>
              <div><dt>Device</dt><dd>{selectedEvent.device_name || "—"}</dd></div>
              <div><dt>Local Event Time</dt><dd>{formatDateTime(selectedEvent.local_event_timestamp)}</dd></div>
              <div><dt>Cloud Received At</dt><dd>{formatDateTime(selectedEvent.server_created_at)}</dd></div>
              <div>
                <dt>Confidence</dt>
                <dd>{selectedEvent.confidence != null ? `${(selectedEvent.confidence * 100).toFixed(1)}%` : "—"}</dd>
              </div>
            </dl>
          </div>
        </div>
      )}
    </div>
  );
}
