import React, { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

const NAV_ITEMS = [
  { to: "/", label: "Overview", end: true },
  { to: "/get-started", label: "Get Started" },
  { to: "/gestures", label: "Gestures & Mappings" },
  { to: "/devices", label: "Devices" },
  { to: "/models", label: "Models" },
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
              {item.label}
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
