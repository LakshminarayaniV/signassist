import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "../src/context/AuthContext";
import { AppContent } from "../src/App";
import { setTokens } from "../src/services/tokenStore";
import { resolveDesktopDownloadUrl } from "../src/components/OnboardingChecklist";

function jsonResp(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function stubDashboardApi({
  user,
  gestures = [],
  mappings = [],
  devices = [],
  activeModel = null,
  failDevices = false,
}) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url, opts) => {
      const u = String(url);
      if (u.endsWith("/api/v1/auth/token/")) {
        return jsonResp({ access: "acc-test", refresh: "ref-test" }, 200);
      }
      if (u.endsWith("/api/v1/accounts/me/")) {
        if (opts?.method === "PATCH") {
          const patch = JSON.parse(opts.body);
          return jsonResp({ ...user, ...patch }, 200);
        }
        return jsonResp(user, 200);
      }
      if (u.includes("/api/v1/gestures/mappings/")) {
        return jsonResp({ count: mappings.length, results: mappings });
      }
      if (u.includes("/api/v1/gestures/")) {
        return jsonResp({ count: gestures.length, results: gestures });
      }
      if (u.includes("/api/v1/devices/")) {
        if (failDevices) {
          return jsonResp({ detail: "Device service temporarily unavailable" }, 503);
        }
        return jsonResp({ count: devices.length, results: devices });
      }
      if (u.endsWith("/api/v1/model-artifacts/active/")) {
        if (activeModel) {
          return jsonResp(activeModel, 200);
        }
        return jsonResp({ detail: "No active model artifact found." }, 404);
      }
      if (u.includes("/api/v1/model-artifacts/")) {
        return jsonResp({ count: 0, results: [] });
      }
      return jsonResp({}, 404);
    })
  );
}

async function renderSignedInRoute(email, initialEntry = "/") {
  const user = userEvent.setup();
  const rendered = render(
    <AuthProvider>
      <MemoryRouter initialEntries={[initialEntry]}>
        <AppContent />
      </MemoryRouter>
    </AuthProvider>
  );
  await user.type(screen.getByLabelText(/cloud email/i), email);
  await user.type(screen.getByLabelText(/password/i), "StrongPassword123!");
  await user.click(screen.getByRole("button", { name: /sign in/i }));
  return { ...rendered, user };
}

describe("Stage 5.2 User Onboarding & Account Experience", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("shows guided verified vs informational checklist for a brand-new user with empty states", async () => {
    stubDashboardApi({
      user: {
        id: 10,
        uuid: "u-new",
        email: "newuser@signassist.test",
        display_name: "",
        email_verified: true,
        date_joined: "2026-12-20T10:00:00Z",
      },
      gestures: [],
      mappings: [],
      devices: [],
      activeModel: null,
    });

    await renderSignedInRoute("newuser@signassist.test", "/");
    expect(await screen.findByText(/0\/5 API Checks Verified/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Windows installer coming soon/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByLabelText(/Verified API Checklist/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Informational Desktop Steps/i)).toBeInTheDocument();
    expect(screen.getByText(/No gestures synced yet/i)).toBeInTheDocument();
    expect(screen.getByText(/No devices connected/i)).toBeInTheDocument();
  });

  it("tracks partially completed onboarding accurately without falsely marking desktop installation", async () => {
    stubDashboardApi({
      user: {
        id: 11,
        uuid: "u-partial",
        email: "partial@signassist.test",
        display_name: "Priya",
        email_verified: true,
        date_joined: "2026-12-19T08:00:00Z",
      },
      devices: [
        {
          id: "dev-1",
          device_name: "Priya-Win11",
          device_type: "desktop",
          key_version: 1,
          is_active: true,
          last_seen_at: "2026-12-20T09:00:00Z",
        },
      ],
      gestures: [{ id: 1, name: "Open Palm", sample_count: 35 }],
      mappings: [],
      activeModel: null,
    });

    await renderSignedInRoute("partial@signassist.test", "/");
    expect(await screen.findByText(/3\/5 API Checks Verified/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Windows installer coming soon/i).length).toBeGreaterThanOrEqual(1);

    const verifiedSection = screen.getByLabelText(/Verified API Checklist/i);
    expect(within(verifiedSection).getAllByText(/^Verified$/i)).toHaveLength(3);
    expect(within(verifiedSection).getAllByText(/^Pending$/i)).toHaveLength(2);
    expect(screen.getByDisplayValue("Priya")).toBeInTheDocument();
  });

  it("does not force completed or existing users through onboarding while keeping Get Started accessible", async () => {
    stubDashboardApi({
      user: {
        id: 1,
        uuid: "u-existing",
        email: "existing@signassist.test",
        display_name: "Existing User",
        email_verified: true,
        date_joined: "2026-11-01T10:00:00Z",
      },
      devices: [
        {
          id: "dev-2",
          device_name: "Studio-PC",
          device_type: "desktop",
          key_version: 2,
          is_active: true,
          last_seen_at: "2026-12-20T12:00:00Z",
        },
      ],
      gestures: [{ id: 5, name: "Fist", sample_count: 40 }],
      mappings: [{ id: 9, gesture_id: 5, action_type: "keyboard_shortcut", action_param: "space", is_active: true }],
      activeModel: {
        id: "art-9",
        pipeline_version: "v1-127d",
        n_classes: 2,
        n_samples: 80,
      },
    });

    const { user } = await renderSignedInRoute("existing@signassist.test", "/");
    expect(await screen.findByText(/5\/5 API Checks Verified/i)).toBeInTheDocument();
    // Collapsed automatically when complete so existing users see dashboard directly
    expect(screen.queryByLabelText(/Verified API Checklist/i)).not.toBeInTheDocument();
    expect(screen.getByDisplayValue("Existing User")).toBeInTheDocument();
    expect(screen.getByText("Fist")).toBeInTheDocument();
    expect(screen.getByText("Studio-PC")).toBeInTheDocument();

    // Existing users can still navigate to Get Started Guide anytime
    await user.click(screen.getByRole("link", { name: /^Get Started$/i }));
    expect(await screen.findByText(/Welcome to SignAssist — Free Setup Guide/i)).toBeInTheDocument();
    expect(screen.getByText(/100% Free/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Gesture registration, camera sample collection, and KNN training happen inside the/i)
    ).toBeInTheDocument();
  });

  it("renders dashboard API error recovery and Get Started link on Devices empty state", async () => {
    stubDashboardApi({
      user: {
        id: 12,
        uuid: "u-err",
        email: "err@signassist.test",
        display_name: "Error Case",
        email_verified: true,
        date_joined: "2026-12-20T01:00:00Z",
      },
      failDevices: true,
    });

    const { user } = await renderSignedInRoute("err@signassist.test", "/");
    expect(await screen.findByText(/Dashboard unavailable/i)).toBeInTheDocument();
    expect(screen.getByText(/Device service temporarily unavailable/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Retry/i })).toBeInTheDocument();

    stubDashboardApi({
      user: {
        id: 12,
        uuid: "u-err",
        email: "err@signassist.test",
        display_name: "Error Case",
        email_verified: true,
        date_joined: "2026-12-20T01:00:00Z",
      },
      devices: [],
    });
    await user.click(screen.getByRole("button", { name: /Retry/i }));
    expect(await screen.findByText(/No devices connected/i)).toBeInTheDocument();
  });

  it("enables Windows download URL only when a genuine non-placeholder release URL is configured", () => {
    expect(resolveDesktopDownloadUrl("")).toBe("");
    expect(resolveDesktopDownloadUrl("https://example.com/signassist.exe")).toBe("");
    expect(resolveDesktopDownloadUrl("https://placeholder.local/app.exe")).toBe("");
    expect(resolveDesktopDownloadUrl("not-a-url")).toBe("");
    expect(resolveDesktopDownloadUrl("https://releases.signassist.org/v1.0/SignAssist-Setup.exe")).toBe(
      "https://releases.signassist.org/v1.0/SignAssist-Setup.exe"
    );
  });
});
