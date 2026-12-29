
import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { signassistApi } from "../services/signassistApi";
import StatusBadge from "../components/StatusBadge";
import { formatDateTime } from "../utils/formatters";

export default function DesktopAppPage() {
  const { isAuthenticated } = useAuth();
  const [release, setRelease] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;

    (async () => {
      try {
        const data = await signassistApi.getLatestRelease();

        if (data?.available && data?.installer_url) {
          if (active) setRelease(data);
          return;
        }
      } catch {
        // Fallback to release manifest
      }

      try {
        const manifestRes = await fetch("/downloads/release-manifest.json");

        if (manifestRes.ok) {
          const manifest = await manifestRes.json();

          if (active && manifest?.available) {
            setRelease(manifest);
            return;
          }
        }
      } catch {
        // Manifest unavailable
      }

      if (active) setRelease(null);
    })().finally(() => {
      if (active) setLoading(false);
    });

    return () => {
      active = false;
    };
  }, []);

  const envUrl = (import.meta.env.VITE_DESKTOP_DOWNLOAD_URL || "").trim();

  const validEnvUrl =
    envUrl && !/example\.com|placeholder|coming-soon/i.test(envUrl)
      ? envUrl
      : "";

  const downloadUrl =
    release?.available && release?.installer_url
      ? release.installer_url
      : validEnvUrl;

  const version = release?.version || "1.0.0";

  const fileName =
    release?.file_name || `SignAssist-Setup-${version}.exe`;

  const isZipPackage = fileName.toLowerCase().endsWith(".zip");

  const requirements = [
    { icon: "▦", title: "Windows", detail: release?.min_os || "10 / 11 (64-bit)" },
    { icon: "◉", title: "Working", detail: "Webcam" },
    { icon: "▤", title: "4 GB RAM", detail: "Minimum" },
    { icon: "</>", title: "Python 3.11+", detail: "For source ZIP" }
  ];

  const steps = isZipPackage
    ? [
        <>Download and extract <code>{fileName}</code>.</>,
        <>Double-click <code>Run-SignAssist.bat</code>.</>,
        <>Sign in with your account.</>,
        <>Your data syncs automatically.</>
      ]
    : [
        <>Download <code>{fileName}</code>.</>,
        <>Complete the setup wizard.</>,
        <>Sign in with your account.</>,
        <>Your data syncs automatically.</>
      ];

  return (
    <div className="sa-download-page">

      <style>{`
        .sa-download-page {
          min-height: 100vh;
          padding: 30px 20px 50px;
          background: #f7f5ff;
          color: #21164f;
        }

        .sa-download-card {
          max-width: 1200px;
          width: 100%;
          margin: 0 auto;
          padding: 32px;
          background: #fff;
          border: 1px solid #e2dcf7;
          border-radius: 27px;
          box-shadow: 0 15px 40px rgba(65,45,130,.09);
        }

        .sa-dc-header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          flex-wrap: wrap;
          gap: 15px;
        }

        .sa-dc-header h1 {
          margin: 0;
          font-size: 29px;
          color: #21164f;
        }

        .sa-dc-subtitle {
          margin: 9px 0 0;
          font-size: 14px;
          color: #77718e;
        }

        .sa-dc-os {
          padding: 8px 15px;
          background: #eeebff;
          color: #5138bd;
          border-radius: 25px;
          font-size: 13px;
          font-weight: 600;
        }

        .sa-dc-description {
          margin: 23px 0;
          color: #716b8d;
          font-size: 14px;
          line-height: 1.8;
        }

        .sa-dc-requirements {
          padding: 17px 20px;
          background: #f1eeff;
          border-radius: 17px;
          font-size: 13px;
          line-height: 1.8;
          color: #51496e;
        }

        .sa-dc-requirements strong {
          color: #30265d;
        }

        .sa-dc-file {
          margin-top: 22px;
          padding: 20px;
          background: #f8f6ff;
          border: 1px solid #eee9ff;
          border-radius: 18px;
        }

        .sa-dc-file-top {
          display: flex;
          align-items: center;
          justify-content: space-between;
          flex-wrap: wrap;
          gap: 15px;
        }

        .sa-dc-file-left {
          display: flex;
          align-items: center;
          gap: 15px;
          min-width: 0;
        }

        .sa-dc-file-icon {
          width: 48px;
          height: 48px;
          display: flex;
          align-items: center;
          justify-content: center;
          background: #e9e3ff;
          border-radius: 13px;
          font-size: 24px;
          color: #5138bd;
          flex-shrink: 0;
        }

        .sa-dc-filename {
          font-size: 16px;
          font-weight: 700;
          color: #30265d;
          overflow-wrap: anywhere;
        }

        .sa-dc-meta {
          margin-top: 5px;
          font-size: 12px;
          color: #77718e;
        }

        .sa-dc-ready {
          padding: 8px 15px;
          background: #d7f9e5;
          color: #138345;
          border-radius: 25px;
          font-size: 12px;
          font-weight: 700;
        }

        .sa-dc-download {
          display: flex;
          align-items: center;
          justify-content: center;
          gap: 12px;
          width: 100%;
          min-height: 58px;
          margin-top: 18px;
          background: linear-gradient(100deg,#573ac7,#4930b9);
          color: white;
          text-decoration: none;
          border-radius: 16px;
          font-size: 17px;
          font-weight: 700;
          transition: .2s ease;
        }

        .sa-dc-download:hover {
          background: #39239e;
          color: white;
          transform: translateY(-2px);
        }

        .sa-dc-checksum {
          margin-top: 15px;
          font-size: 12px;
          color: #716b8d;
          line-height: 1.7;
        }

        .sa-dc-checksum summary,
        .sa-dc-notes summary {
          cursor: pointer;
          color: #4934ba;
          font-weight: 600;
        }

        .sa-dc-checksum code {
          display: block;
          margin-top: 8px;
          padding: 10px;
          background: #f1eeff;
          border-radius: 9px;
          overflow-wrap: anywhere;
        }

        .sa-dc-notes {
          margin-top: 14px;
          font-size: 13px;
          color: #716b8d;
          line-height: 1.7;
        }

        .sa-dc-install {
          margin-top: 25px;
          padding-top: 23px;
          border-top: 1px solid #e5e0f5;
        }

        .sa-dc-install h3 {
          margin: 0 0 19px;
          font-size: 20px;
          color: #21164f;
        }

        .sa-dc-steps {
          display: grid;
          grid-template-columns: repeat(4, 1fr);
          gap: 17px;
        }

        .sa-dc-step {
          display: flex;
          align-items: flex-start;
          gap: 11px;
          min-width: 0;
        }

        .sa-dc-number {
          width: 35px;
          height: 35px;
          flex-shrink: 0;
          display: flex;
          align-items: center;
          justify-content: center;
          background: #e7e0ff;
          color: #4934ba;
          border-radius: 50%;
          font-weight: 700;
        }

        .sa-dc-step-text {
          padding-top: 5px;
          font-size: 13px;
          line-height: 1.7;
          color: #51496e;
        }

        .sa-dc-login {
          margin-top: 22px;
          padding: 22px;
          background: #f1eeff;
          border-radius: 17px;
        }

        .sa-dc-login h3 {
          margin: 12px 0 7px;
          font-size: 19px;
          color: #30265d;
        }

        .sa-dc-login p {
          color: #716b8d;
          font-size: 14px;
          line-height: 1.6;
        }

        .sa-dc-login-actions {
          display: flex;
          gap: 10px;
          flex-wrap: wrap;
        }

        .sa-dc-footer {
          display: flex;
          justify-content: space-between;
          flex-wrap: wrap;
          gap: 12px;
          margin-top: 22px;
          font-size: 13px;
        }

        .sa-dc-footer a {
          color: #6046c8;
          text-decoration: none;
        }

        @media(max-width: 750px) {
          .sa-dc-steps {
            grid-template-columns: repeat(2,1fr);
          }
        }

        @media(max-width: 480px) {
          .sa-download-page {
            padding: 18px 10px;
          }

          .sa-download-card {
            padding: 20px 15px;
            border-radius: 20px;
          }

          .sa-dc-header h1 {
            font-size: 23px;
          }

          .sa-dc-steps {
            grid-template-columns: 1fr;
          }

          .sa-dc-download {
            font-size: 15px;
          }

          .sa-dc-file {
            padding: 14px;
          }
        }
      `}</style>

      <div className="sa-download-card">

        {/* Header */}
        <div className="sa-dc-header">
          <div>
            <h1>SignAssist Desktop Download Centre</h1>

            <p className="sa-dc-subtitle">
              Version {version} · Offline-first gesture recognition &amp; cloud sync
            </p>
          </div>

          <span className="sa-dc-os">
            ● {release?.min_os || "Windows 10 / 11 (64-bit)"}
          </span>
        </div>

        {/* Description */}
        <p className="sa-dc-description">
          SignAssist uses MediaPipe 21-landmark hand tracking and
          personalized KNN gesture recognition locally on your PC.
          Your gestures, mappings, training samples, models and
          activity history sync with your cloud account.
        </p>

        {/* Requirements */}
        <div className="sa-dc-requirements">
          <strong>System Requirements</strong>
          <br />

          {release?.min_os || "Windows 10 / 11 (64-bit)"}
          {" · "}Working webcam
          {" · "}4 GB RAM minimum
          <br />

          Python 3.11+ (source ZIP) or Windows Installer
          <br />

          Internet connection for multi-device cloud sync
        </div>

        {/* Download Section */}
        {isAuthenticated && (
          <div className="sa-dc-file">

            {loading ? (
              <p>Checking latest release...</p>
            ) : downloadUrl ? (
              <>
                <div className="sa-dc-file-top">

                  <div className="sa-dc-file-left">
                    <div className="sa-dc-file-icon">▤</div>

                    <div>
                      <div className="sa-dc-filename">
                        {fileName}
                      </div>

                      <div className="sa-dc-meta">
                        {release?.file_size_mb
                          ? `${release.file_size_mb} MB`
                          : "Windows Package"}
                        {" · "}
                        {release?.published_at
                          ? `Published ${formatDateTime(release.published_at)}`
                          : "Ready to Download"}
                      </div>
                    </div>
                  </div>

                  <span className="sa-dc-ready">
                    ✓ Ready
                  </span>

                </div>

                <a
                  href={downloadUrl}
                  download={isZipPackage ? fileName : undefined}
                  target={isZipPackage ? undefined : "_blank"}
                  rel={isZipPackage ? undefined : "noopener noreferrer"}
                  className="sa-dc-download"
                >
                  <span style={{ fontSize: 23 }}>↓</span>
                  Download {isZipPackage ? "SignAssist Desktop" : "Installer"}
                </a>

                {/* Checksum */}
                {release?.sha256_checksum && (
                  <div className="sa-dc-checksum">

                    🛡 SHA-256 checksum available

                    <details>
                      <summary>Verify file integrity</summary>

                      <code>
                        {release.sha256_checksum}
                      </code>
                    </details>

                  </div>
                )}

                {/* Release Notes */}
                {release?.release_notes && (
                  <div className="sa-dc-notes">
                    <details>
                      <summary>View Release Notes</summary>

                      <p>{release.release_notes}</p>
                    </details>
                  </div>
                )}

              </>
            ) : (
              <div>
                <StatusBadge tone="neutral">
                  Installer Coming Soon
                </StatusBadge>

                <p>
                  No public installer is available yet.
                  Please check back later.
                </p>
              </div>
            )}

          </div>
        )}

        {/* Login Section */}
        {!isAuthenticated && (
          <div className="sa-dc-login">

            <StatusBadge tone="brand">
              Sign In Required
            </StatusBadge>

            <h3>Sign in to download SignAssist</h3>

            <p>
              Connect your desktop application with your
              SignAssist account to access your synced data.
            </p>

            <div className="sa-dc-login-actions">

              <Link
                to="/login?next=/desktop-app"
                className="sa-btn sa-btn-primary"
              >
                Sign In
              </Link>

              <Link
                to="/register"
                className="sa-btn sa-btn-secondary"
              >
                Create Account
              </Link>

            </div>

          </div>
        )}

        {/* Installation */}
        <div className="sa-dc-install">

          <h3>⚡ Quick Installation</h3>

          <div className="sa-dc-steps">

            {steps.map((step, index) => (
              <div className="sa-dc-step" key={index}>

                <div className="sa-dc-number">
                  {index + 1}
                </div>

                <div className="sa-dc-step-text">
                  {step}
                </div>

              </div>
            ))}

          </div>

        </div>

        {/* Footer */}
        {!isAuthenticated && (
          <div className="sa-dc-footer">
            <Link to="/">← Back to Home</Link>
            <Link to="/tutorials">View Tutorials</Link>
            <Link to="/login">Sign In</Link>
          </div>
        )}

      </div>
    </div>
  );
}
