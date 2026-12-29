import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "../src/context/AuthContext";
import { AppContent } from "../src/App";
import { signassistApi } from "../src/services/signassistApi";
import { resetApiClientState } from "../src/services/apiClient";
import {
  clearTokens,
  getAccessToken,
  getRefreshToken,
  setTokens,
} from "../src/services/tokenStore";

function jsonResp(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Stage 5.4 Unmocked Fetch API, JWT Refresh & Routing Verification", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    clearTokens();
    resetApiClientState();
  });

  it("allows public register, verify-email, resend-verification, forgot-password, and reset-password without prior JWT", async () => {
    const fetchSpy = vi.fn(async (url, opts) => {
      const u = String(url);
      expect(opts?.headers?.Authorization).toBeUndefined();
      if (u.endsWith("/api/v1/accounts/register/")) {
        return jsonResp({ detail: "Registration successful." }, 201);
      }
      if (u.endsWith("/api/v1/accounts/verify-email/")) {
        return jsonResp({ detail: "Email verified successfully." }, 200);
      }
      if (u.endsWith("/api/v1/accounts/resend-verification/")) {
        return jsonResp({ detail: "Verification resent." }, 200);
      }
      if (u.endsWith("/api/v1/accounts/forgot-password/")) {
        return jsonResp({ detail: "Reset link sent." }, 200);
      }
      if (u.endsWith("/api/v1/accounts/reset-password/")) {
        return jsonResp({ detail: "Password reset complete." }, 200);
      }
      return jsonResp({}, 404);
    });
    vi.stubGlobal("fetch", fetchSpy);

    expect(getAccessToken()).toBeNull();
    await expect(
      signassistApi.register({ email: "pub@example.com", password: "StrongPassword!2026" })
    ).resolves.toMatchObject({ detail: "Registration successful." });
    await expect(
      signassistApi.verifyEmail("tok_1234567890123456")
    ).resolves.toMatchObject({ detail: "Email verified successfully." });
    await expect(
      signassistApi.resendVerification("pub@example.com")
    ).resolves.toMatchObject({ detail: "Verification resent." });
    await expect(
      signassistApi.forgotPassword("pub@example.com")
    ).resolves.toMatchObject({ detail: "Reset link sent." });
    await expect(
      signassistApi.resetPassword("tok_1234567890123456", "NewStrong!2026")
    ).resolves.toMatchObject({ detail: "Password reset complete." });

    expect(fetchSpy).toHaveBeenCalledTimes(5);
  });

  it("refreshes expired JWT access token on 401 and retries protected request transparently", async () => {
    setTokens("expired-access", "valid-refresh-1");

    const fetchSpy = vi.fn(async (url, opts) => {
      const u = String(url);
      if (u.endsWith("/api/v1/accounts/me/") && opts?.headers?.Authorization === "Bearer expired-access") {
        return jsonResp({ detail: "Token is expired" }, 401);
      }
      if (u.endsWith("/api/v1/auth/token/refresh/")) {
        return jsonResp({ access: "fresh-access-2", refresh: "rotated-refresh-2" }, 200);
      }
      if (u.endsWith("/api/v1/accounts/me/") && opts?.headers?.Authorization === "Bearer fresh-access-2") {
        return jsonResp({ id: 7, email: "jwt@example.com", display_name: "JWT User" }, 200);
      }
      return jsonResp({}, 404);
    });
    vi.stubGlobal("fetch", fetchSpy);

    const profile = await signassistApi.getProfile();
    expect(profile.email).toBe("jwt@example.com");
    expect(getAccessToken()).toBe("fresh-access-2");
    expect(getRefreshToken()).toBe("rotated-refresh-2");
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it("handles direct URL navigation and UI flows for registration, verification, and password reset using .sa-login-card layout", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        const u = String(url);
        if (u.endsWith("/api/v1/accounts/register/")) {
          return jsonResp(
            { detail: "Registration successful. Check your email.", email_verified: false },
            201
          );
        }
        if (u.endsWith("/api/v1/accounts/verify-email/")) {
          return jsonResp({ detail: "Email verified successfully. You may now log in." }, 200);
        }
        if (u.endsWith("/api/v1/accounts/reset-password/")) {
          return jsonResp({ detail: "Password has been reset successfully." }, 200);
        }
        return jsonResp({}, 404);
      })
    );

    const { container, unmount } = render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/register"]}>
          <AppContent />
        </MemoryRouter>
      </AuthProvider>
    );
    expect(container.querySelector(".sa-login-card")).not.toBeNull();
    await user.type(screen.getByLabelText(/^username$/i), "new_user");
    await user.type(screen.getByLabelText(/email address/i), "new@example.com");
    await user.type(screen.getByLabelText(/^password$/i), "StrongPassword!2026");
    await user.type(screen.getByLabelText(/confirm password/i), "StrongPassword!2026");
    await user.click(screen.getByRole("button", { name: /create account/i }));
    expect(await screen.findByText(/registration successful/i)).toBeInTheDocument();
    unmount();

    const verRender = render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/verify-email?token=verify_token_12345678"]}>
          <AppContent />
        </MemoryRouter>
      </AuthProvider>
    );
    expect(await screen.findByText(/email verified successfully/i)).toBeInTheDocument();
    verRender.unmount();

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/reset-password?token=reset_token_12345678"]}>
          <AppContent />
        </MemoryRouter>
      </AuthProvider>
    );
    expect(screen.getByDisplayValue("reset_token_12345678")).toBeInTheDocument();
    await user.type(screen.getByLabelText(/^new password$/i), "UpdatedStrong!2026");
    await user.type(screen.getByLabelText(/confirm new password/i), "UpdatedStrong!2026");
    await user.click(screen.getByRole("button", { name: /reset password/i }));
    await waitFor(() => {
      expect(screen.getByText(/password has been reset successfully/i)).toBeInTheDocument();
    });
  });
});
