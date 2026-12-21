import React, { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

const NAV_ITEMS = [
  {
    to: "/",
    label: "Overview",
    end: true,
    icon: (
      <svg className="sa-nav-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden="true">
        <rect x="3" y="3" width="6" height="6" rx="1.5" />
        <rect x="11" y="3" width="6" height="6" rx="1.5" />
        <rect x="3" y="11" width="6" height="6" rx="1.5" />
        <rect x="11" y="11" width="6" height="6" rx="1.5" />
      </svg>
    ),
  },
  {
    to: "/get-started",
    label: "Get Started",
    icon: (
      <svg className="sa-nav-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden="true">
        <path d="M10 3v14M3 10h14" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    to: "/gestures",
    label: "Gestures & Mappings",
    icon: (
      <svg className="sa-nav-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden="true">
        <path d="M7 10V5.5a1.5 1.5 0 0 1 3 0V10m0-3.5a1.5 1.5 0 0 1 3 0V10m0-2a1.5 1.5 0 0 1 3 0v4.5a4.5 4.5 0 0 1-9 0V9a1.5 1.5 0 0 1 3 0" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    ),
  },
  {
    to: "/devices",
    label: "Devices",
    icon: (
      <svg className="sa-nav-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden="true">
        <rect x="3" y="4" width="14" height="10" rx="1.5" />
        <path d="M7 17h6M10 14v3" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    to: "/models",
    label: "Models",
    icon: (
      <svg className="sa-nav-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden="true">
        <path d="M10 2.5 16.5 6v8L10 17.5 3.5 14V6L10 2.5Z" strokeLinejoin="round" />
        <path d="M3.5 6 10 9.5 16.5 6M10 9.5v8" strokeLinejoin="round" />
      </svg>
    ),
  },
];

export default function Layout() {
  const { user, logout } = useAuth();
  const [navOpen, setNavOpen] = useState(false);

  const handleLogout = async () => {
    setNavOpen(false);
    await logout();
  };

  return (
    <div className="sa-app-shell">
      {navOpen && (
        <div
          className="sa-sidebar-backdrop"
          onClick={() => setNavOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside className={`sa-sidebar ${navOpen ? "open" : ""}`} aria-label="Primary Navigation">
        <div className="sa-brand">
          <div className="sa-brand-mark" aria-hidden="true">
            S
          </div>
          <div>
            <span className="sa-brand-title">SignAssist</span>
            <span className="sa-brand-sub">Cloud Companion</span>
          </div>
        </div>

        <nav className="sa-nav">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => `sa-nav-link ${isActive ? "active" : ""}`}
              onClick={() => setNavOpen(false)}
            >
              {item.icon}
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="sa-sidebar-footer">
          <div className="sa-user-chip">
            <div className="sa-user-chip-name">
              {user?.display_name || user?.email || "Account"}
            </div>
            <div className="sa-user-chip-email">{user?.email}</div>
          </div>
          <button
            type="button"
            className="sa-btn sa-btn-secondary"
            onClick={handleLogout}
          >
            Sign Out
          </button>
        </div>
      </aside>

      <div className="sa-main-wrap">
        <header className="sa-topbar">
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <button
              type="button"
              className="sa-menu-btn"
              onClick={() => setNavOpen((v) => !v)}
              aria-expanded={navOpen}
              aria-label="Toggle navigation menu"
            >
              Menu
            </button>
            <h1 className="sa-page-heading">SignAssist Cloud Dashboard</h1>
          </div>
          <span className="sa-badge sa-badge-brand">Cloud Account</span>
        </header>

        <main className="sa-content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
