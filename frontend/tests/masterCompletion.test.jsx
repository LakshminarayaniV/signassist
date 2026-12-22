import React from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import DevicesPage from "../src/pages/DevicesPage";
import DashboardPage from "../src/pages/DashboardPage";
import { AuthProvider } from "../src/context/AuthContext";
import { setTokens } from "../src/services/tokenStore";

function jsonResp(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Master Completion: Device Status & Password Change", () => {
  it("renders truthful connection_status badges and resync indicator on DevicesPage", async () => {
    setTokens("acc-1", "ref-1");
    const devices = [
      {
        id: "dev-1",
        device_name: "Workstation Online",
        device_type: "desktop",
        os_info: "Windows 11",
        is_active: true,
        connection_status: "online",
        key_version: 1,
        master_key_version: "v1",
        registered_at: "2026-12-01T08:00:00Z",
        last_seen_at: "2026-12-22T12:00:00Z",
        last_sync_pull_at: "2026-12-22T11:59:00Z",
        requires_full_resync: true,
      },
      {
        id: "dev-2",
        device_name: "Laptop Idle",
        device_type: "desktop",
        os_info: "Windows 10",
        is_active: true,
        connection_status: "idle",
        key_version: 1,
        master_key_version: "v1",
        registered_at: "2026-12-01T08:00:00Z",
        last_seen_at: "2026-12-22T06:00:00Z",
        last_sync_pull_at: null,
        requires_full_resync: false,
      },
      {
        id: "dev-3",
        device_name: "Old Desktop",
        device_type: "desktop",
        os_info: "Windows 11",
        is_active: true,
        connection_status: "offline",
        key_version: 1,
        master_key_version: "v1",
        registered_at: "2026-11-01T08:00:00Z",
        last_seen_at: null,
        last_sync_pull_at: null,
        requires_full_resync: false,
      },
      {
        id: "dev-4",
        device_name: "Lost Tablet",
        device_type: "desktop",
        os_info: "Windows 11",
        is_active: false,
        connection_status: "revoked",
        key_version: 1,
        master_key_version: "v1",
        registered_at: "2026-10-01T08:00:00Z",
        last_seen_at: null,
        last_sync_pull_at: null,
        requires_full_resync: false,
      },
    ];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        if (String(url).includes("/api/v1/devices/?page=")) {
          return jsonResp({ count: devices.length, results: devices });
        }
        return jsonResp({}, 404);
      })
    );

    render(
      <MemoryRouter>
        <DevicesPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("Workstation Online")).toBeInTheDocument();
    expect(screen.getByText("Online")).toBeInTheDocument();
    expect(screen.getByText("Idle")).toBeInTheDocument();
    expect(screen.getByText("Offline")).toBeInTheDocument();
    expect(screen.getByText("Revoked")).toBeInTheDocument();
    expect(screen.getByText("Resync Pending")).toBeInTheDocument();
  });

  it("validates and submits password change on DashboardPage", async () => {
    const user = userEvent.setup();
    setTokens("acc-1", "ref-1");

    let postedBody = null;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, opts) => {
        const u = String(url);
        if (u.endsWith("/api/v1/accounts/me/")) {
          return jsonResp({
            id: 1,
            email: "alice@example.com",
            display_name: "Alice",
            email_verified: true,
          });
        }
        if (u.includes("/api/v1/gestures/?page=")) return jsonResp({ count: 0, results: [] });
        if (u.includes("/api/v1/gestures/mappings/?page=")) return jsonResp({ count: 0, results: [] });
        if (u.includes("/api/v1/devices/?page=")) {
          return jsonResp({
            count: 1,
            results: [
              {
                id: "dev-1",
                device_name: "Alice PC",
                device_type: "desktop",
                os_info: "Windows 11",
                is_active: true,
                connection_status: "online",
                key_version: 1,
                registered_at: "2026-12-01T08:00:00Z",
                last_seen_at: "2026-12-22T12:00:00Z",
              },
            ],
          });
        }
        if (u.endsWith("/api/v1/model-artifacts/active/")) return jsonResp({}, 404);
        if (u.endsWith("/api/v1/accounts/change-password/")) {
          postedBody = JSON.parse(opts.body);
          return jsonResp({ detail: "Password changed successfully. Please sign in again on other devices." });
        }
        return jsonResp({}, 404);
      })
    );

    render(
      <MemoryRouter>
        <AuthProvider>
          <DashboardPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText("Password & Security")).toBeInTheDocument();
    expect(screen.getByText(/1 online now/i)).toBeInTheDocument();

    // Mismatch shows inline error without hitting backend
    await user.type(screen.getByLabelText("Current Password"), "OldPass!123");
    await user.type(screen.getByLabelText("New Password"), "NewPass!456");
    await user.type(screen.getByLabelText("Confirm New Password"), "Different!789");
    await user.click(screen.getByRole("button", { name: /change password/i }));
    expect(await screen.findByText(/new passwords do not match/i)).toBeInTheDocument();
    expect(postedBody).toBeNull();

    // Matching passwords submit to API
    await user.clear(screen.getByLabelText("Confirm New Password"));
    await user.type(screen.getByLabelText("Confirm New Password"), "NewPass!456");
    await user.click(screen.getByRole("button", { name: /change password/i }));
    expect(await screen.findByText(/password changed successfully/i)).toBeInTheDocument();
    expect(postedBody).toEqual({
      current_password: "OldPass!123",
      new_password: "NewPass!456",
    });
  });
});
