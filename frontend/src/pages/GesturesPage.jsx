import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  ACTION_TYPE_LABELS,
  ACTION_TYPE_OPTIONS,
  signassistApi,
} from "../services/signassistApi";
import ConfirmModal from "../components/ConfirmModal";
import FeedbackBanner from "../components/FeedbackBanner";
import StatusBadge from "../components/StatusBadge";
import { EmptyState, ErrorState, LoadingState } from "../components/StateViews";
import { extractResults, formatDateTime } from "../utils/formatters";

export default function GesturesPage() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [gestures, setGestures] = useState([]);
  const [mappings, setMappings] = useState([]);
  const [feedback, setFeedback] = useState({ type: "", message: "" });
  const [busy, setBusy] = useState(false);

  // Create / Edit Gesture form
  const [gestureName, setGestureName] = useState("");
  const [gestureDesc, setGestureDesc] = useState("");
  const [editingGesture, setEditingGesture] = useState(null);

  // Create Mapping form
  const [mapGestureId, setMapGestureId] = useState("");
  const [mapActionType, setMapActionType] = useState("keyboard_shortcut");
  const [mapActionParam, setMapActionParam] = useState("");
  const [mapIsActive, setMapIsActive] = useState(true);

  // Samples inspector drawer
  const [inspectedGesture, setInspectedGesture] = useState(null);
  const [samples, setSamples] = useState([]);
  const [samplesLoading, setSamplesLoading] = useState(false);

  // Confirm delete modal
  const [pendingDelete, setPendingDelete] = useState(null);

  const loadData = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
    }
    setError("");
    try {
      const [gResp, mResp] = await Promise.all([
        signassistApi.listGestures(),
        signassistApi.listMappings(),
      ]);
      const gList = extractResults(gResp);
      setGestures(gList);
      setMappings(extractResults(mResp));
      setMapGestureId((prev) =>
        prev && gList.some((g) => String(g.id) === String(prev))
          ? prev
          : gList[0]
          ? String(gList[0].id)
          : ""
      );
    } catch (err) {
      setError(err?.message || "Failed to load gestures and mappings.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleGestureSubmit = async (e) => {
    e.preventDefault();
    const cleaned = gestureName.trim();
    if (!cleaned) {
      setFeedback({ type: "error", message: "Gesture name is required." });
      return;
    }

    setBusy(true);
    setFeedback({ type: "", message: "" });
    try {
      if (editingGesture) {
        await signassistApi.updateGesture(editingGesture.id, {
          name: cleaned,
          description: gestureDesc.trim(),
        });
        setFeedback({ type: "success", message: `Updated gesture "${cleaned}".` });
      } else {
        await signassistApi.createGesture({
          name: cleaned,
          description: gestureDesc.trim(),
        });
        setFeedback({ type: "success", message: `Created gesture "${cleaned}".` });
      }
      setGestureName("");
      setGestureDesc("");
      setEditingGesture(null);
      await loadData(true);
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Could not save gesture." });
    } finally {
      setBusy(false);
    }
  };

  const handleMappingSubmit = async (e) => {
    e.preventDefault();
    if (!mapGestureId) {
      setFeedback({ type: "error", message: "Select a gesture before adding a mapping." });
      return;
    }
    setBusy(true);
    setFeedback({ type: "", message: "" });
    try {
      await signassistApi.createMapping({
        gesture_id: Number(mapGestureId),
        action_type: mapActionType,
        action_param: mapActionParam.trim(),
        is_active: mapIsActive,
      });
      setMapActionParam("");
      setFeedback({ type: "success", message: "Gesture mapping created." });
      await loadData(true);
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Could not create mapping." });
    } finally {
      setBusy(false);
    }
  };

  const handleToggleMappingActive = async (mapping) => {
    setBusy(true);
    setFeedback({ type: "", message: "" });
    try {
      await signassistApi.updateMapping(mapping.id, {
        is_active: !mapping.is_active,
      });
      setFeedback({
        type: "success",
        message: !mapping.is_active ? "Mapping activated." : "Mapping deactivated.",
      });
      await loadData(true);
    } catch (err) {
      setFeedback({
        type: "error",
        message: err?.message || "Could not change mapping status.",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleInspectSamples = async (gesture) => {
    setInspectedGesture(gesture);
    setSamplesLoading(true);
    try {
      const resp = await signassistApi.listGestureSamples(gesture.id);
      setSamples(extractResults(resp));
    } catch (err) {
      setFeedback({
        type: "error",
        message: err?.message || "Failed to load gesture sample metadata.",
      });
    } finally {
      setSamplesLoading(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!pendingDelete) return;
    setBusy(true);
    setFeedback({ type: "", message: "" });
    try {
      if (pendingDelete.kind === "gesture") {
        await signassistApi.deleteGesture(pendingDelete.item.id);
        setFeedback({
          type: "success",
          message: `Deleted gesture "${pendingDelete.item.name}".`,
        });
        if (inspectedGesture?.id === pendingDelete.item.id) {
          setInspectedGesture(null);
          setSamples([]);
        }
      } else {
        await signassistApi.deleteMapping(pendingDelete.item.id);
        setFeedback({ type: "success", message: "Deleted gesture mapping." });
      }
      setPendingDelete(null);
      await loadData(true);
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Delete failed." });
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return <LoadingState message="Loading gestures and action mappings..." />;
  }

  if (error) {
    return <ErrorState title="Could not load gestures" message={error} onRetry={() => loadData(false)} />;
  }

  const gestureById = Object.fromEntries(gestures.map((g) => [g.id, g]));
  const selectedActionMeta =
    ACTION_TYPE_OPTIONS.find((opt) => opt.value === mapActionType) || ACTION_TYPE_OPTIONS[0];

  return (
    <>
      <FeedbackBanner
        type={feedback.type}
        message={feedback.message}
        onDismiss={() => setFeedback({ type: "", message: "" })}
      />

      <section className="sa-card" aria-label="Register or Edit Gesture">
        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">
              {editingGesture ? `Edit Gesture: ${editingGesture.name}` : "Create Cloud Gesture"}
            </h2>
            <p className="sa-card-subtitle">
              Create or organize gesture definitions synced across all your devices.
            </p>
          </div>
          {editingGesture && (
            <button
              type="button"
              className="sa-btn sa-btn-secondary sa-btn-sm"
              onClick={() => {
                setEditingGesture(null);
                setGestureName("");
                setGestureDesc("");
              }}
            >
              Cancel Edit
            </button>
          )}
        </div>

        <form onSubmit={handleGestureSubmit} className="sa-form-grid">
          <div className="sa-field">
            <label htmlFor="gesture-name-input" className="sa-label">
              Gesture Name
            </label>
            <input
              id="gesture-name-input"
              type="text"
              className="sa-input"
              placeholder="e.g. Open Palm"
              value={gestureName}
              onChange={(e) => setGestureName(e.target.value)}
              disabled={busy}
            />
          </div>
          <div className="sa-field">
            <label htmlFor="gesture-desc-input" className="sa-label">
              Description (optional)
            </label>
            <input
              id="gesture-desc-input"
              type="text"
              className="sa-input"
              placeholder="Brief note for this gesture"
              value={gestureDesc}
              onChange={(e) => setGestureDesc(e.target.value)}
              disabled={busy}
            />
          </div>
          <div>
            <button type="submit" className="sa-btn sa-btn-primary" disabled={busy}>
              {editingGesture ? "Save Changes" : "Add Gesture"}
            </button>
          </div>
        </form>
      </section>

      <section className="sa-card" aria-label="Registered Gestures List">
        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">Registered Gestures ({gestures.length})</h2>
            <p className="sa-card-subtitle">
              Click Inspect Samples to verify synced desktop sample metadata.
            </p>
          </div>
        </div>

        {gestures.length === 0 ? (
          <EmptyState
            title="No gestures found"
            message="Add a gesture above or capture hand landmark samples in the Windows desktop app before syncing."
            action={
              <Link to="/get-started" className="sa-btn sa-btn-secondary sa-btn-sm">
                Beginner Setup Guide
              </Link>
            }
          />
        ) : (
          <div className="sa-table-wrap">
            <table className="sa-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Description</th>
                  <th>Samples</th>
                  <th>Updated</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {gestures.map((g) => (
                  <tr key={g.id}>
                    <td>
                      <strong>{g.name}</strong>
                    </td>
                    <td>{g.description || <span style={{ color: "var(--text-muted)" }}>—</span>}</td>
                    <td>{g.sample_count ?? 0}</td>
                    <td>{formatDateTime(g.updated_at)}</td>
                    <td>
                      <div className="sa-actions-cell">
                        <button
                          type="button"
                          className="sa-btn sa-btn-secondary sa-btn-sm"
                          onClick={() => handleInspectSamples(g)}
                        >
                          Inspect Samples
                        </button>
                        <button
                          type="button"
                          className="sa-btn sa-btn-secondary sa-btn-sm"
                          onClick={() => {
                            setEditingGesture(g);
                            setGestureName(g.name);
                            setGestureDesc(g.description || "");
                          }}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          className="sa-btn sa-btn-danger sa-btn-sm"
                          onClick={() => setPendingDelete({ kind: "gesture", item: g })}
                        >
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {inspectedGesture && (
        <section className="sa-card" aria-label="Synced Sample Metadata">
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">
                Sample Metadata for &ldquo;{inspectedGesture.name}&rdquo;
              </h2>
              <p className="sa-card-subtitle">
                Read-only view showing coordinate format and capture dimensions.
              </p>
            </div>
            <button
              type="button"
              className="sa-btn sa-btn-secondary sa-btn-sm"
              onClick={() => {
                setInspectedGesture(null);
                setSamples([]);
              }}
            >
              Close
            </button>
          </div>
          {samplesLoading ? (
            <p className="sa-card-subtitle">Loading sample metadata...</p>
          ) : samples.length === 0 ? (
            <EmptyState
              title="No cloud samples recorded"
              message="Samples captured cleanly in the desktop app will sync here once uploaded."
            />
          ) : (
            <div className="sa-table-wrap">
              <table className="sa-table">
                <thead>
                  <tr>
                    <th>Sample UUID</th>
                    <th>Coordinate Format</th>
                    <th>Capture Dimensions</th>
                    <th>Captured</th>
                  </tr>
                </thead>
                <tbody>
                  {samples.map((s) => (
                    <tr key={s.id}>
                      <td className="sa-mono">{String(s.uuid).slice(0, 12)}…</td>
                      <td>
                        <StatusBadge
                          tone={s.coordinate_space === "pixel_int_z_float" ? "success" : "neutral"}
                        >
                          {s.coordinate_space || "normalized_unit"}
                        </StatusBadge>
                      </td>
                      <td>
                        {s.capture_width && s.capture_height
                          ? `${s.capture_width} × ${s.capture_height}`
                          : "Normalized / Unspecified"}
                      </td>
                      <td>{formatDateTime(s.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      <section className="sa-card" aria-label="Gesture-to-Action Mappings">
        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">Gesture-to-Action Mappings ({mappings.length})</h2>
            <p className="sa-card-subtitle">
              Only one active mapping per gesture is permitted at a time.
            </p>
          </div>
        </div>

        <form onSubmit={handleMappingSubmit} className="sa-form-grid" style={{ marginBottom: 18 }}>
          <div className="sa-field">
            <label htmlFor="map-gesture-select" className="sa-label">
              Gesture
            </label>
            <select
              id="map-gesture-select"
              className="sa-select"
              value={mapGestureId}
              onChange={(e) => setMapGestureId(e.target.value)}
              disabled={busy || gestures.length === 0}
            >
              {gestures.length === 0 ? (
                <option value="">No gestures available</option>
              ) : (
                gestures.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.name}
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="sa-field">
            <label htmlFor="map-action-select" className="sa-label">
              Action Type
            </label>
            <select
              id="map-action-select"
              className="sa-select"
              value={mapActionType}
              onChange={(e) => setMapActionType(e.target.value)}
              disabled={busy}
            >
              {ACTION_TYPE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div className="sa-field">
            <label htmlFor="map-param-input" className="sa-label">
              Action Parameter
            </label>
            <input
              id="map-param-input"
              type="text"
              className="sa-input"
              placeholder={selectedActionMeta.paramPlaceholder}
              value={mapActionParam}
              onChange={(e) => setMapActionParam(e.target.value)}
              disabled={busy}
            />
          </div>

          <div className="sa-field">
            <label className="sa-label" style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <input
                type="checkbox"
                checked={mapIsActive}
                onChange={(e) => setMapIsActive(e.target.checked)}
                disabled={busy}
              />
              Set Active
            </label>
            <button
              type="submit"
              className="sa-btn sa-btn-primary"
              disabled={busy || gestures.length === 0}
            >
              Create Mapping
            </button>
          </div>
        </form>

        {mappings.length === 0 ? (
          <EmptyState
            title="No gesture mappings yet"
            message="Bind a gesture above to trigger cursor, media, volume, or app actions."
          />
        ) : (
          <div className="sa-table-wrap">
            <table className="sa-table">
              <thead>
                <tr>
                  <th>Gesture</th>
                  <th>Action</th>
                  <th>Parameter</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {mappings.map((m) => (
                  <tr key={m.id}>
                    <td>
                      <strong>{gestureById[m.gesture_id]?.name || `Gesture #${m.gesture_id}`}</strong>
                    </td>
                    <td>{ACTION_TYPE_LABELS[m.action_type] || m.action_type}</td>
                    <td>{m.action_param || <span style={{ color: "var(--text-muted)" }}>—</span>}</td>
                    <td>
                      <StatusBadge tone={m.is_active ? "success" : "neutral"}>
                        {m.is_active ? "Active" : "Inactive"}
                      </StatusBadge>
                    </td>
                    <td>
                      <div className="sa-actions-cell">
                        <button
                          type="button"
                          className="sa-btn sa-btn-secondary sa-btn-sm"
                          disabled={busy}
                          onClick={() => handleToggleMappingActive(m)}
                        >
                          {m.is_active ? "Deactivate" : "Activate"}
                        </button>
                        <button
                          type="button"
                          className="sa-btn sa-btn-danger sa-btn-sm"
                          disabled={busy}
                          onClick={() => setPendingDelete({ kind: "mapping", item: m })}
                        >
                          Delete
                        </button>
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
        open={Boolean(pendingDelete)}
        title={
          pendingDelete?.kind === "gesture" ? "Delete Gesture?" : "Delete Action Mapping?"
        }
        message={
          pendingDelete?.kind === "gesture"
            ? `Delete "${pendingDelete.item.name}" and its cloud samples/mappings? This change will sync to your desktop devices.`
            : "Remove this gesture-to-action mapping?"
        }
        confirmLabel="Delete"
        danger
        busy={busy}
        onCancel={() => setPendingDelete(null)}
        onConfirm={handleConfirmDelete}
      />
    </>
  );
}
