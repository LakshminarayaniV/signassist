import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App from "../src/App";
import { getAccessToken, getRefreshToken } from "../src/services/tokenStore";

function jsonResp(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Authentication & Dashboard Overview", () => {
  it("renders login without public signup and displays auth errors cleanly", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResp({ detail: "No active account found with the given credentials" }, 401)
      )
    );

    window.history.pushState({}, "", "/login");
    render(<App />);
    expect(screen.getByRole("button", { name: /sign in/i })).toBeInTheDocument();
    expect(screen.queryByText(/create account/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/sign up/i)).not.toBeInTheDocument();

    await user.type(screen.getByLabelText(/username or email/i), "alice@example.com");
    await user.type(screen.getByLabelText(/password/i), "WrongPass123");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    expect(
      await screen.findByText(/no active account found with the given credentials/i)
    ).toBeInTheDocument();
    expect(getAccessToken()).toBeNull();
    expect(localStorage.length).toBe(0);
  });

  it("logs in, renders profile, empty states, handles API retry, and logs out cleanly", async () => {
    const user = userEvent.setup();
    let failGesturesOnce = true;
    const blacklistSpy = vi.fn();

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, opts) => {
        const u = String(url);
        if (u.endsWith("/api/v1/auth/token/")) {
          return jsonResp({ access: "acc-1", refresh: "ref-1" }, 200);
        }
        if (u.endsWith("/api/v1/auth/token/blacklist/")) {
          blacklistSpy(JSON.parse(opts.body));
          return jsonResp({}, 200);
        }
        if (u.endsWith("/api/v1/accounts/me/")) {
          return jsonResp({
            id: 1,
            uuid: "u-1",
            email: "alice@signassist.local",
            display_name: "Alice",
            date_joined: "2026-11-01T10:00:00Z",
          });
        }
        if (u.includes("/api/v1/gestures/mappings/")) {
          return jsonResp({ count: 0, results: [] });
        }
        if (u.includes("/api/v1/gestures/")) {
          if (failGesturesOnce) {
            failGesturesOnce = false;
            return jsonResp({ detail: "Temporary upstream outage" }, 503);
          }
          return jsonResp({ count: 0, results: [] });
        }
        if (u.includes("/api/v1/devices/")) {
          return jsonResp({ count: 0, results: [] });
        }
        if (u.endsWith("/api/v1/model-artifacts/active/")) {
          return jsonResp({ detail: "No active model artifact found." }, 404);
        }
        return jsonResp({ detail: "Not found" }, 404);
      })
    );

    window.history.pushState({}, "", "/login");
    render(<App />);
    await user.type(screen.getByLabelText(/username or email/i), "alice@signassist.local");
    await user.type(screen.getByLabelText(/password/i), "StrongPassword123!");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    // Initial transient failure renders ErrorState with Retry button
    expect(await screen.findByText(/dashboard unavailable/i)).toBeInTheDocument();
    expect(screen.getByText(/temporary upstream outage/i)).toBeInTheDocument();

    // Retry recovers and displays empty states + user profile
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText(/no gestures synced yet/i)).toBeInTheDocument();
    expect(screen.getByText(/no devices connected/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Alice/i).length).toBeGreaterThan(0);

    // Verify no persistent storage tokens leaked
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(getAccessToken()).toBe("acc-1");

    // Sign Out blacklists refresh token and wipes memory
    await user.click(screen.getByRole("button", { name: /sign out/i }));
    await waitFor(() => {
      expect(screen.getAllByRole("link", { name: /sign in/i }).length).toBeGreaterThan(0);
    });
    expect(blacklistSpy).toHaveBeenCalledWith({ refresh: "ref-1" });
    expect(getAccessToken()).toBeNull();
    expect(getRefreshToken()).toBeNull();
  });
});
