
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

const STATUS_LABEL = {
  VALIDATED: "Ready",
  PENDING: "Checking",
  FAILED: "Needs Attention",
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
    } catch {
      setError("Unable to load your saved models. Please try again.");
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
        setFeedback({
          type: "success",
          message: "Your model is ready to use!",
        });
      } else {
        setFeedback({
          type: "error",
          message: "This model could not be loaded. Please train it again.",
        });
      }

      await loadModels(true);
    } catch {
      setFeedback({
        type: "error",
        message: "Unable to check this model. Please try again.",
      });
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
        message: "Model activated successfully! Your desktop devices will receive it during their next sync.",
      });

      setPendingActivate(null);
      await loadModels(true);
    } catch {
      setFeedback({
        type: "error",
        message: "Unable to activate this model. Please try again.",
      });
    } finally {
      setBusyId(null);
    }
  };

  if (loading) {
    return <LoadingState message="Loading your saved models..." />;
  }

  if (error) {
    return (
      <ErrorState
        title="Could not load models"
        message={error}
        onRetry={() => loadModels(false)}
      />
    );
  }

  const activeArtifact = artifacts.find((a) => a.is_active);

  return (
    <>
      {/* Page Header */}
      <div className="sa-page-header">
        <div>
          <h2 className="sa-card-title" style={{ fontSize: 21 }}>
            Saved Gesture Models
          </h2>

          <p className="sa-page-subtitle">
            View and manage your trained gesture models.
          </p>
        </div>
      </div>

      {/* Feedback */}
      <FeedbackBanner
        type={feedback.type}
        message={feedback.message}
        onDismiss={() => setFeedback({ type: "", message: "" })}
      />

      {/* Active Model */}
      <section className="sa-card" aria-label="Currently Active Model">

        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">
              Currently Active Model
            </h2>

            <p className="sa-card-subtitle">
              This model is currently being used by your desktop app.
            </p>
          </div>

          {activeArtifact ? (
            <StatusBadge tone="success">
              Active
            </StatusBadge>
          ) : (
            <StatusBadge tone="neutral">
              No Active Model
            </StatusBadge>
          )}
        </div>

        {activeArtifact ? (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
              gap: 20,
              marginTop: 15,
            }}
          >
            <div>
              <div style={{ fontSize: 24, fontWeight: 700, color: "var(--text-primary)" }}>
                {activeArtifact.n_samples || 0}
              </div>
              <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
                Training Samples
              </div>
            </div>

            <div>
              <div style={{ fontSize: 24, fontWeight: 700, color: "var(--text-primary)" }}>
                {activeArtifact.n_classes || 0}
              </div>
              <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
                Gestures Trained
              </div>
            </div>

            <div>
              <div style={{ fontSize: 14, fontWeight: 600, color: "var(--text-primary)" }}>
                {activeArtifact.trained_on_device_name || "Desktop"}
              </div>
              <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
                Trained On
              </div>
            </div>

            <div>
              <div style={{ fontSize: 14, fontWeight: 600, color: "var(--text-primary)" }}>
                {activeArtifact.activated_at
                  ? formatDateTime(activeArtifact.activated_at)
                  : "Recently activated"}
              </div>
              <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
                Last Activated
              </div>
            </div>
          </div>
        ) : (
          <div style={{ padding: "12px 0" }}>
            <p className="sa-card-subtitle">
              No model is currently active. Choose a ready model
              from your saved models below and activate it.
            </p>
          </div>
        )}
      </section>

      {/* Model History */}
      <section className="sa-card" aria-label="Previous Models">

        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">
              Previous Models ({artifacts.length})
            </h2>

            <p className="sa-card-subtitle">
              Manage your trained models and choose which one to use.
            </p>
          </div>

          <button
            type="button"
            className="sa-btn sa-btn-secondary sa-btn-sm"
            onClick={() => loadModels(false)}
            disabled={Boolean(busyId)}
          >
            ↻ Refresh
          </button>
        </div>

        {artifacts.length === 0 ? (
          <EmptyState
            title="No saved models yet"
            message="Train a gesture model using your SignAssist desktop application. Your saved models will appear here."
            action={
              <Link
                to="/get-started"
                className="sa-btn sa-btn-secondary sa-btn-sm"
              >
                View Training Guide
              </Link>
            }
          />
        ) : (
          <div className="sa-table-wrap">
            <table className="sa-table">

              <thead>
                <tr>
                  <th>Model</th>
                  <th>Training Details</th>
                  <th>Status</th>
                  <th>Date</th>
                  <th>Actions</th>
                </tr>
              </thead>

              <tbody>
                {artifacts.map((art) => (
                  <tr key={art.id}>

                    {/* Model */}
                    <td>
                      <strong>Gesture Model</strong>

                      <div
                        style={{
                          fontSize: 12,
                          color: "var(--text-muted)",
                          marginTop: 4,
                        }}
                      >
                        {art.trained_on_device_name || "Desktop"}
                      </div>
                    </td>

                    {/* Training Details */}
                    <td>
                      <div>
                        {art.n_samples} training samples
                      </div>

                      <div
                        style={{
                          fontSize: 12,
                          color: "var(--text-muted)",
                          marginTop: 4,
                        }}
                      >
                        {art.n_classes} gestures
                      </div>
                    </td>

                    {/* Status */}
                    <td>
                      <div
                        style={{
                          display: "flex",
                          gap: 6,
                          flexWrap: "wrap",
                        }}
                      >
                        <StatusBadge
                          tone={
                            STATUS_TONE[art.validation_status] || "neutral"
                          }
                        >
                          {STATUS_LABEL[art.validation_status] || "Unknown"}
                        </StatusBadge>

                        {art.is_active && (
                          <StatusBadge tone="brand">
                            Active
                          </StatusBadge>
                        )}
                      </div>
                    </td>

                    {/* Date */}
                    <td>
                      {formatDateTime(art.created_at)}
                    </td>

                    {/* Actions */}
                    <td>
                      <div className="sa-actions-cell">

                        {art.validation_status !== "VALIDATED" && (
                          <button
                            type="button"
                            className="sa-btn sa-btn-secondary sa-btn-sm"
                            disabled={busyId === art.id}
                            onClick={() => handleValidate(art)}
                          >
                            {busyId === art.id
                              ? "Checking..."
                              : art.validation_status === "FAILED"
                              ? "Check Again"
                              : "Check Model"}
                          </button>
                        )}

                        {art.validation_status === "VALIDATED" &&
                          !art.is_active && (
                            <button
                              type="button"
                              className="sa-btn sa-btn-primary sa-btn-sm"
                              disabled={Boolean(busyId)}
                              onClick={() => setPendingActivate(art)}
                            >
                              Activate
                            </button>
                          )}

                        {art.is_active && (
                          <span
                            style={{
                              fontSize: 12,
                              color: "var(--text-muted)",
                            }}
                          >
                            Currently in use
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

      {/* Activation Confirmation */}
      <ConfirmModal
        open={Boolean(pendingActivate)}
        title="Activate This Model?"
        message={
          pendingActivate
            ? `Do you want to use this model? It contains ${pendingActivate.n_samples} training samples and ${pendingActivate.n_classes} gestures.`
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
