import { describe, expect, it, vi } from "vitest";
import {
  ApiError,
  apiRequest,
  setUnauthorizedHandler,
} from "../src/services/apiClient";
import {
  clearTokens,
  getAccessToken,
  getRefreshToken,
  setTokens,
} from "../src/services/tokenStore";

describe("Token Security & Single-Flight Refresh", () => {
  it("keeps tokens strictly in memory and never touches localStorage or sessionStorage", () => {
    setTokens("access-abc", "refresh-xyz");
    expect(getAccessToken()).toBe("access-abc");
    expect(getRefreshToken()).toBe("refresh-xyz");
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);

    clearTokens();
    expect(getAccessToken()).toBeNull();
    expect(getRefreshToken()).toBeNull();
  });

  it("coalesces concurrent 401 refreshes into one refresh request and updates rotated tokens", async () => {
    setTokens("expired-access", "refresh-1");

    let refreshCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, opts) => {
        if (String(url).endsWith("/api/v1/auth/token/refresh/")) {
          refreshCalls += 1;
          return new Response(
            JSON.stringify({ access: "fresh-access", refresh: "refresh-2" }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }

        if (opts?.headers?.Authorization === "Bearer expired-access") {
          return new Response(JSON.stringify({ detail: "Token expired" }), {
            status: 401,
            headers: { "Content-Type": "application/json" },
          });
        }

        return new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      })
    );

    const [r1, r2] = await Promise.all([
      apiRequest("/api/v1/gestures/"),
      apiRequest("/api/v1/devices/"),
    ]);

    expect(r1).toEqual({ ok: true });
    expect(r2).toEqual({ ok: true });
    expect(refreshCalls).toBe(1);
    expect(getAccessToken()).toBe("fresh-access");
    expect(getRefreshToken()).toBe("refresh-2");
    expect(localStorage.length).toBe(0);
  });

  it("clears memory tokens and triggers unauthorized handler when refresh fails", async () => {
    setTokens("expired-access", "bad-refresh");
    const onExpired = vi.fn();
    setUnauthorizedHandler(onExpired);

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        return new Response(JSON.stringify({ detail: "Token blacklisted" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        });
      })
    );

    await expect(apiRequest("/api/v1/accounts/me/")).rejects.toBeInstanceOf(ApiError);
    expect(getAccessToken()).toBeNull();
    expect(getRefreshToken()).toBeNull();
    expect(onExpired).toHaveBeenCalledTimes(1);
  });
});
