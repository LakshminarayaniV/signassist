import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { signassistApi } from "../services/signassistApi";
import ConfirmModal from "../components/ConfirmModal";
import FeedbackBanner from "../components/FeedbackBanner";
import StatusBadge from "../components/StatusBadge";
import { EmptyState, ErrorState, LoadingState } from "../components/StateViews";
import { extractResults, formatDateTime } from "../utils/formatters";

const STATUS_TONE = {
  VALIDATED: "success",
  PENDING: "warning",
  FAILED: "danger",
};

export default function ModelsPage() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [artifacts, setArtifacts] = useState([]);
  const [feedback, setFeedback] = useState({ type: "", message: "" });
  const [busyId, setBusyId] = useState(null);
  const [pendingActivate, setPendingActivate] = useState(null);

  const loadModels = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
    }
    setError("");
    try {
      const resp = await signassistApi.listModelArtifacts();
      setArtifacts(extractResults(resp));
    } catch (err) {
      setError(err?.message || "Failed to load model artifacts.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadModels();
  }, [loadModels]);

  const handleValidate = async (artifact) => {
    setBusyId(artifact.id);
    setFeedback({ type: "", message: "" });
    try {
      const updated = await signassistApi.validateModelArtifact(artifact.id);
      if (updated.validation_status === "VALIDATED") {
        setFeedback({ type: "success", message: "Model artifact validated successfully." });
      } else {
        setFeedback({
          type: "error",
          message: updated.validation_error || "Model artifact failed validation.",
        });
      }
      await loadModels(true);
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Validation failed." });
    } finally {
      setBusyId(null);
    }
  };

  const handleConfirmActivate = async () => {
    if (!pendingActivate) return;
    setBusyId(pendingActivate.id);
    setFeedback({ type: "", message: "" });
    try {
      await signassistApi.activateModelArtifact(pendingActivate.id);
      setFeedback({
        type: "success",
        message: "Model artifact activated. Connected desktops will pull it on their next sync.",
      });
      setPendingActivate(null);
      await loadModels(true);
    } catch (err) {
      setFeedback({ type: "error", message: err?.message || "Activation failed." });
    } finally {
      setBusyId(null);
    }
  };

  if (loading) {
    return <LoadingState message="Loading model artifact history..." />;
  }

  if (error) {
    return <ErrorState title="Could not load models" message={error} onRetry={() => loadModels(false)} />;
  }

  const activeArtifact = artifacts.find((a) => a.is_active);

  return (
    <>
      <div className="sa-page-header">
        <div>
          <h2 className="sa-card-title" style={{ fontSize: 20 }}>KNN Model Artifacts</h2>
          <p className="sa-page-subtitle">
            Inspect, validate, and activate cloud-synced NPZ gesture models.
          </p>
        </div>
      </div>

      <FeedbackBanner
        type={feedback.type}
        message={feedback.message}
        onDismiss={() => setFeedback({ type: "", message: "" })}
      />

      <section className="sa-card" aria-label="Active Cloud Model">
        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">Active Cloud Model</h2>
            <p className="sa-card-subtitle">
              Desktop apps securely download and reconstruct validated NPZ artifacts without pickle
              code execution.
            </p>
          </div>
          {activeArtifact ? (
            <StatusBadge tone="success">Active</StatusBadge>
          ) : (
            <StatusBadge tone="neutral">No Active Model</StatusBadge>
          )}
        </div>

        {activeArtifact ? (
          <div style={{ display: "grid", gap: 8, fontSize: 13.5 }}>
            <div>
              <strong>Pipeline:</strong> {activeArtifact.pipeline_version} (
              {activeArtifact.feature_dimension}D features · k={activeArtifact.knn_k})
            </div>
            <div>
              <strong>Dataset:</strong> {activeArtifact.n_samples} samples across{" "}
              {activeArtifact.n_classes} classes (
              {Object.keys(activeArtifact.label_map || {}).join(", ") || "—"})
            </div>
            <div>
              <strong>Trained On:</strong>{" "}
              {activeArtifact.trained_on_device_name || "Desktop device"} · Activated{" "}
              {formatDateTime(activeArtifact.activated_at)}
            </div>
            <div>
              <strong>Weights Checksum:</strong>{" "}
              <span className="sa-mono">{activeArtifact.weights_checksum}</span>
            </div>
          </div>
        ) : (
          <p className="sa-card-subtitle">
            No model artifact is currently marked active for this account. Validate and activate a
            model from the history table below.
          </p>
        )}
      </section>

      <section className="sa-card" aria-label="Model Artifact History">
        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">Model Artifact History ({artifacts.length})</h2>
            <p className="sa-card-subtitle">
              Only validated artifacts belonging to your account can be activated.
            </p>
          </div>
          <button
            type="button"
            className="sa-btn sa-btn-secondary sa-btn-sm"
            onClick={() => loadModels(false)}
            disabled={Boolean(busyId)}
          >
            Refresh
          </button>
        </div>

        {artifacts.length === 0 ? (
          <EmptyState
            title="No model artifacts uploaded"
            message="Train a KNN model in your SignAssist Windows desktop application to upload a secure NPZ artifact."
            action={
              <Link to="/get-started" className="sa-btn sa-btn-secondary sa-btn-sm">
                Desktop Training Guide
              </Link>
            }
          />
        ) : (
          <div className="sa-table-wrap">
            <table className="sa-table">
              <thead>
                <tr>
                  <th>Model / Device</th>
                  <th>Metrics</th>
                  <th>Checksum</th>
                  <th>Status</th>
                  <th>Created</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {artifacts.map((art) => (
                  <tr key={art.id}>
                    <td>
                      <strong>{art.pipeline_version}</strong>
                      <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                        {art.trained_on_device_name || "Unknown device"}
                      </div>
                      {art.validation_error && (
                        <div style={{ fontSize: 12, color: "var(--danger)", marginTop: 4 }}>
                          {art.validation_error}
                        </div>
                      )}
                    </td>
                    <td>
                      <div>
                        {art.n_samples} samples · {art.n_classes} classes
                      </div>
                      <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                        k={art.knn_k} · conf≥{art.confidence_threshold} · dist≤
                        {art.distance_threshold}
                      </div>
                    </td>
                    <td className="sa-mono">
                      {art.weights_checksum
                        ? `${String(art.weights_checksum).slice(0, 12)}…`
                        : "—"}
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <StatusBadge tone={STATUS_TONE[art.validation_status] || "neutral"}>
                          {art.validation_status}
                        </StatusBadge>
                        {art.is_active && <StatusBadge tone="brand">Active</StatusBadge>}
                      </div>
                    </td>
                    <td>{formatDateTime(art.created_at)}</td>
                    <td>
                      <div className="sa-actions-cell">
                        {art.validation_status !== "VALIDATED" && (
                          <button
                            type="button"
                            className="sa-btn sa-btn-secondary sa-btn-sm"
                            disabled={busyId === art.id}
                            onClick={() => handleValidate(art)}
                          >
                            {busyId === art.id ? "Validating..." : "Validate"}
                          </button>
                        )}
                        {art.validation_status === "VALIDATED" && !art.is_active && (
                          <button
                            type="button"
                            className="sa-btn sa-btn-primary sa-btn-sm"
                            disabled={busyId === art.id}
                            onClick={() => setPendingActivate(art)}
                          >
                            Activate
                          </button>
                        )}
                        {art.is_active && (
                          <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                            In use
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
        open={Boolean(pendingActivate)}
        title="Activate Model Artifact?"
        message={
          pendingActivate
            ? `Promote this ${pendingActivate.pipeline_version} model (${pendingActivate.n_classes} classes, ${pendingActivate.n_samples} samples) as the active cloud model for your desktop devices?`
            : ""
        }
        confirmLabel="Activate Model"
        busy={Boolean(busyId)}
        onCancel={() => setPendingActivate(null)}
        onConfirm={handleConfirmActivate}
      />
    </>
  );
}
