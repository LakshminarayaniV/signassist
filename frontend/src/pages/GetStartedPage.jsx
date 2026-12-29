
import React from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import StatusBadge from "../components/StatusBadge";
import { resolveDesktopDownloadUrl } from "../components/OnboardingChecklist";

export default function GetStartedPage() {
  const { user } = useAuth();
  const downloadUrl = resolveDesktopDownloadUrl();

  return (
    <>
      {/* Page Header */}
      <section className="sa-card">
        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">
              Complete SignAssist Tutorials
            </h2>
            <p className="sa-card-subtitle">
              Learn how to use the SignAssist website and desktop
              application with simple step-by-step guides.
            </p>
          </div>
          <StatusBadge tone="success">Free Tutorials</StatusBadge>
        </div>

        <p style={{
          margin: 0,
          fontSize: 13.5,
          color: "var(--text-secondary)",
          lineHeight: 1.7
        }}>
          Welcome{user?.email ? `, ${user.email}` : ""}!
          Explore both tutorials to learn how to manage your
          gestures, customize actions, control your computer,
          and synchronize your devices.
        </p>
      </section>

      {/* Two Main Tutorial Sections */}
      <div className="sa-two-col">

        {/* WEBSITE TUTORIAL */}
        <section className="sa-card">
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">
                1. Website Tutorial
              </h2>
              <p className="sa-card-subtitle">
                Learn to manage your account and cloud dashboard.
              </p>
            </div>
            <StatusBadge tone="brand">Website</StatusBadge>
          </div>

          <div style={{
            display: "grid",
            gap: 18,
            marginTop: 12
          }}>

            <div>
              <strong>Step 1. Account Overview</strong>
              <p className="sa-card-subtitle">
                Understand your dashboard and explore the
                features available in SignAssist.
              </p>
              <Link to="/" className="sa-btn sa-btn-secondary sa-btn-sm">
                View Dashboard
              </Link>
            </div>

            <div>
              <strong>Step 2. Gestures &amp; Mappings</strong>
              <p className="sa-card-subtitle">
                View your registered gestures and assign
                actions such as mouse clicks, scrolling,
                media controls, and keyboard shortcuts.
              </p>
              <Link to="/gestures" className="sa-btn sa-btn-secondary sa-btn-sm">
                Explore Gestures
              </Link>
            </div>

            <div>
              <strong>Step 3. Device Management</strong>
              <p className="sa-card-subtitle">
                View connected computers, check their
                synchronization status, and manage your devices.
              </p>
              <Link to="/devices" className="sa-btn sa-btn-secondary sa-btn-sm">
                Manage Devices
              </Link>
            </div>

            <div>
              <strong>Step 4. Model Management</strong>
              <p className="sa-card-subtitle">
                View your trained gesture models and activate
                the model you want to use.
              </p>
              <Link to="/models" className="sa-btn sa-btn-secondary sa-btn-sm">
                Explore Models
              </Link>
            </div>

            <div>
              <strong>Step 5. Activity History</strong>
              <p className="sa-card-subtitle">
                Review your previous gesture activities and
                executed actions.
              </p>
            </div>

            <div>
              <strong>Step 6. Profile &amp; Settings</strong>
              <p className="sa-card-subtitle">
                Manage your account information, password,
                and application preferences.
              </p>
            </div>

          </div>
        </section>

        {/* DESKTOP APP TUTORIAL */}
        <section className="sa-card">
          <div className="sa-card-header">
            <div>
              <h2 className="sa-card-title">
                2. Desktop App Tutorial
              </h2>
              <p className="sa-card-subtitle">
                Learn to control your computer using hand gestures.
              </p>
            </div>
            <StatusBadge tone="neutral">Windows App</StatusBadge>
          </div>

          <div style={{
            display: "grid",
            gap: 18,
            marginTop: 12
          }}>

            <div>
              <strong>Step 1. Download &amp; Installation</strong>
              <p className="sa-card-subtitle">
                Download and install SignAssist on your
                Windows computer.
              </p>

              {downloadUrl ? (
                <a
                  href={downloadUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="sa-btn sa-btn-primary sa-btn-sm"
                >
                  Download Desktop App
                </a>
              ) : (
                <StatusBadge tone="warning">
                  Installer Coming Soon
                </StatusBadge>
              )}
            </div>

            <div>
              <strong>Step 2. Webcam Setup</strong>
              <p className="sa-card-subtitle">
                Connect your webcam, allow camera access,
                and position your hand clearly in front
                of the camera.
              </p>
            </div>

            <div>
              <strong>Step 3. Register Hand Gestures</strong>
              <p className="sa-card-subtitle">
                Create your own gestures and capture
                hand movements using your webcam.
              </p>
            </div>

            <div>
              <strong>Step 4. Train Your Gesture Model</strong>
              <p className="sa-card-subtitle">
                Collect gesture samples and train the
                system to recognize your hand movements.
              </p>
            </div>

            <div>
              <strong>Step 5. Gesture Controls</strong>
              <p className="sa-card-subtitle">
                Use recognized gestures to move the cursor,
                click, scroll, adjust volume, and control
                keyboard shortcuts.
              </p>
            </div>

            <div>
              <strong>Step 6. Cloud Synchronization</strong>
              <p className="sa-card-subtitle">
                Sign in to your account and synchronize
                your gestures, settings, and trained models
                across your connected computers.
              </p>
            </div>

          </div>
        </section>

      </div>

      {/* Help Section */}
      <section className="sa-card">
        <div className="sa-card-header">
          <div>
            <h2 className="sa-card-title">
              Ready to Explore SignAssist?
            </h2>
            <p className="sa-card-subtitle">
              Start with the website or download the desktop
              application to experience gesture-based control.
            </p>
          </div>
        </div>

        <div style={{
          display: "flex",
          flexWrap: "wrap",
          gap: 10,
          marginTop: 12
        }}>
          <Link to="/gestures" className="sa-btn sa-btn-primary">
            Explore Dashboard
          </Link>

          {downloadUrl && (
            <a
              href={downloadUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="sa-btn sa-btn-secondary"
            >
              Download Desktop App
            </a>
          )}
        </div>
      </section>
    </>
  );
}
