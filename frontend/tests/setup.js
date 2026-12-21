import "@testing-library/jest-dom";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";
import { resetApiClientState, setUnauthorizedHandler } from "../src/services/apiClient";
import { clearTokens } from "../src/services/tokenStore";

beforeEach(() => {
  clearTokens();
  resetApiClientState();
  setUnauthorizedHandler(null);
  localStorage.clear();
  sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
