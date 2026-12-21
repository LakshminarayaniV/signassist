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
      detail: "Registration successful. Please check your email to verify your account.",
    });
    const user = userEvent.setup();
    renderRoute("/register");

    await user.type(screen.getByLabelText(/display name/i), "Alice");
    await user.type(screen.getByLabelText(/email address/i), "alice@example.com");
    await user.type(screen.getByLabelText(/^password$/i), "StrongPassword!2026");
    await user.type(screen.getByLabelText(/confirm password/i), "StrongPassword!2026");
    await user.click(screen.getByRole("button", { name: /create account/i }));

    expect(await screen.findByText(/registration successful/i)).toBeInTheDocument();
    expect(signassistApi.register).toHaveBeenCalledWith({
      email: "alice@example.com",
      password: "StrongPassword!2026",
      display_name: "Alice",
    });
  });

  it("verifies email token from URL and supports resend", async () => {
    signassistApi.verifyEmail.mockResolvedValue({
      detail: "Email verified successfully. You may now log in.",
    });
    signassistApi.resendVerification.mockResolvedValue({
      detail: "If an unverified account exists for that email, a new verification link has been sent.",
    });
    const user = userEvent.setup();
    renderRoute("/verify-email?token=abc123456789012345");

    expect(await screen.findByText(/email verified successfully/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/resend verification email/i), "alice@example.com");
    await user.click(screen.getByRole("button", { name: /resend verification email/i }));
    await waitFor(() => {
      expect(signassistApi.resendVerification).toHaveBeenCalledWith("alice@example.com");
    });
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
