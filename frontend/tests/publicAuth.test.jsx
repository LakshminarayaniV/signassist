import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "../src/context/AuthContext";
import { AppContent } from "../src/App";
import { signassistApi } from "../src/services/signassistApi";

vi.mock("../src/services/signassistApi", () => ({
  signassistApi: {
    login: vi.fn(),
    logout: vi.fn(),
    getProfile: vi.fn(),
    register: vi.fn(),
    verifyEmail: vi.fn(),
    verifyEmailCode: vi.fn(),
    resendVerification: vi.fn(),
    forgotPassword: vi.fn(),
    resetPassword: vi.fn(),
    listGestures: vi.fn(),
    listDevices: vi.fn(),
    listModels: vi.fn(),
  },
}));

function renderRoute(initialEntry) {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[initialEntry]}>
        <AppContent />
      </MemoryRouter>
    </AuthProvider>
  );
}

describe("Stage 5.1 Public Auth Flows", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("registers a new account and displays verification prompt", async () => {
    signassistApi.register.mockResolvedValue({
      detail: "Registration successful. A verification code has been sent to your email address.",
    });
    const user = userEvent.setup();
    renderRoute("/register");

    await user.type(screen.getByLabelText(/display name/i), "Alice");
    await user.type(screen.getByLabelText(/^username$/i), "alice_user");
    await user.type(screen.getByLabelText(/email address/i), "alice@example.com");
    await user.type(screen.getByLabelText(/^password$/i), "StrongPassword!2026");
    await user.type(screen.getByLabelText(/confirm password/i), "StrongPassword!2026");
    await user.click(screen.getByRole("button", { name: /create account/i }));

    expect(await screen.findByText(/registration successful/i)).toBeInTheDocument();
    expect(signassistApi.register).toHaveBeenCalledWith({
      username: "alice_user",
      email: "alice@example.com",
      password: "StrongPassword!2026",
      confirm_password: "StrongPassword!2026",
      display_name: "Alice",
    });
    expect(screen.getByLabelText(/email address/i)).toHaveValue("alice@example.com");
  });

  it("requests a verification link without showing 6-digit OTP inputs", async () => {
    signassistApi.resendVerification.mockResolvedValue({
      detail: "If an unverified account exists for that email, a new verification link has been sent.",
    });

    const user = userEvent.setup();
    renderRoute("/verify-email");

    expect(screen.queryByLabelText(/verification digit 1/i)).not.toBeInTheDocument();
    await user.type(screen.getByLabelText(/email address/i), "alice@example.com");
    await user.click(screen.getByRole("button", { name: /send verification link/i }));

    await waitFor(() => {
      expect(signassistApi.resendVerification).toHaveBeenCalledWith("alice@example.com");
    });
    expect(await screen.findByText(/new verification link has been sent/i)).toBeInTheDocument();
  });

  it("verifies email token from URL once even under React.StrictMode", async () => {
    signassistApi.verifyEmail.mockResolvedValue({
      detail: "Email verified successfully. You may now log in.",
    });
    render(
      <React.StrictMode>
        <AuthProvider>
          <MemoryRouter initialEntries={["/verify-email?token=strictmode_token_12345"]}>
            <AppContent />
          </MemoryRouter>
        </AuthProvider>
      </React.StrictMode>
    );
    expect(await screen.findByText(/email verified successfully/i)).toBeInTheDocument();
    expect(signassistApi.verifyEmail).toHaveBeenCalledTimes(1);
    expect(signassistApi.verifyEmail).toHaveBeenCalledWith("strictmode_token_12345");
  });

  it("shows error and resend form for invalid, expired, or reused token", async () => {
    signassistApi.verifyEmail.mockRejectedValue(
      new Error("Invalid or expired verification token.")
    );
    renderRoute("/verify-email?token=expired_or_reused_token_123");
    expect(await screen.findByText(/invalid or expired verification token/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/email address/i)).toBeInTheDocument();
  });

  it("submits forgot password and reset password flows", async () => {
    signassistApi.forgotPassword.mockResolvedValue({
      detail: "If an account exists for that email, a password reset link has been sent.",
    });
    signassistApi.resetPassword.mockResolvedValue({
      detail: "Password has been reset successfully. Please log in with your new password.",
    });

    const user = userEvent.setup();
    renderRoute("/forgot-password");
    await user.type(screen.getByLabelText(/email address/i), "alice@example.com");
    await user.click(screen.getByRole("button", { name: /send reset link/i }));
    expect(await screen.findByText(/password reset link has been sent/i)).toBeInTheDocument();

    renderRoute("/reset-password?token=resettoken1234567890");
    await user.type(screen.getByLabelText(/^new password$/i), "NewStrongPassword!2026");
    await user.type(screen.getByLabelText(/confirm new password/i), "NewStrongPassword!2026");
    await user.click(screen.getByRole("button", { name: /reset password/i }));
    expect(await screen.findByText(/password has been reset successfully/i)).toBeInTheDocument();
  });
});
