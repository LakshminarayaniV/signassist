import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App, { AppContent } from "../src/App";
import { AuthProvider } from "../src/context/AuthContext";

function jsonResp(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Landing, Activity History, Download Centre & Profile Settings", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders public landing page at / without redirecting to login", () => {
    window.history.pushState({}, "", "/");
    render(<App />);
    expect(
      screen.getByRole("heading", { name: /control your computer with personalized hand gestures/i })
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /create free account/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /sign in to download/i })).toHaveAttribute(
      "href",
      "/login?next=/desktop-app"
    );
  });

  it("gates desktop download behind login on /desktop-app", () => {
    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/desktop-app"]}>
          <AppContent />
        </MemoryRouter>
      </AuthProvider>
    );
    expect(screen.getByText(/sign in to download/i)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /download signassist desktop/i })).not.toBeInTheDocument();
  });

  it("renders Activity History, filters, details modal, and Profile password change", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, opts) => {
        const u = String(url);
        if (u.includes("/api/v1/auth/token/")) {
          return jsonResp({ access: "acc-1", refresh: "ref-1" });
        }
        if (u.includes("/api/v1/accounts/me/")) {
          return jsonResp({
            id: 1,
            email: "alice@example.com",
            display_name: "Alice",
            email_verified: true,
            date_joined: "2026-01-01T00:00:00Z",
          });
        }
        if (u.includes("/api/v1/devices/")) {
          return jsonResp({
            count: 1,
            results: [{ id: "dev-1", device_name: "Alice-PC-1", is_active: true }],
          });
        }
        if (u.includes("/api/v1/activities/")) {
          return jsonResp({
            count: 1,
            next: null,
            previous: null,
            results: [
              {
                id: 10,
                event_uuid: "ev-uuid-1",
                device_id: "dev-1",
                device_name: "Alice-PC-1",
                activity_type: "gesture_recognized",
                gesture_name: "Open Palm",
                action_type: "cursor_move",
                action_description: "Moved cursor",
                confidence: 0.96,
                local_event_timestamp: "2026-12-22T10:00:00Z",
                server_created_at: "2026-12-22T10:00:01Z",
              },
            ],
          });
        }
        if (u.includes("/api/v1/accounts/change-password/") && opts?.method === "POST") {
          return jsonResp({ detail: "Password changed successfully." });
        }
        if (u.includes("/api/v1/releases/latest/")) {
          return jsonResp({
            available: true,
            version: "1.2.0",
            installer_url: "https://github.com/LakshminarayaniV/signassist/releases/download/v1.2.0/SignAssist-Setup-1.2.0.exe",
            release_notes: "Full cloud sync",
            min_os: "Windows 10 / 11 (64-bit)",
            file_size_mb: 82.0,
          });
        }
        return jsonResp({ count: 0, results: [] });
      })
    );

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/login"]}>
          <AppContent />
        </MemoryRouter>
      </AuthProvider>
    );

    await user.type(screen.getByLabelText(/username or email/i), "alice@example.com");
    await user.type(screen.getByLabelText(/password/i), "StrongPassword123!");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => {
      expect(screen.getAllByRole("link", { name: /activity history/i }).length).toBeGreaterThan(0);
    });

    await user.click(screen.getAllByRole("link", { name: /activity history/i })[0]);
    expect(await screen.findByText("Open Palm")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /inspect/i }));
    expect(await screen.findByText(/ev-uuid-1/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /close/i }));

    await user.click(screen.getByRole("link", { name: /profile & settings/i }));
    await user.type(screen.getByLabelText(/current password/i), "StrongPassword123!");
    await user.type(screen.getByLabelText(/^new password$/i), "NewStrongPassword456!");
    await user.type(screen.getByLabelText(/confirm new password/i), "NewStrongPassword456!");
    await user.click(screen.getByRole("button", { name: /update password/i }));
    expect(await screen.findByText(/password changed successfully/i)).toBeInTheDocument();
  });
});
