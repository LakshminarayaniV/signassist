import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { signassistApi } from "../services/signassistApi";
import { setUnauthorizedHandler } from "../services/apiClient";
import { clearTokens, getRefreshToken, setTokens } from "../services/tokenStore";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [authError, setAuthError] = useState("");
  const [isLoggingIn, setIsLoggingIn] = useState(false);

  const handleForcedLogout = useCallback((message) => {
    clearTokens();
    setUser(null);
    if (message) {
      setAuthError(message);
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(handleForcedLogout);
    return () => setUnauthorizedHandler(null);
  }, [handleForcedLogout]);

  const login = useCallback(async (email, password) => {
    setIsLoggingIn(true);
    setAuthError("");
    try {
      const tokenResp = await signassistApi.login(email, password);
      if (!tokenResp?.access) {
        throw new Error("Login succeeded without returning an access token.");
      }
      setTokens(tokenResp.access, tokenResp.refresh || null);
      const profile = await signassistApi.getProfile();
      setUser(profile);
      return profile;
    } catch (err) {
      clearTokens();
      setUser(null);
      const msg = err?.message || "Sign in failed. Please check your credentials.";
      setAuthError(msg);
      throw err;
    } finally {
      setIsLoggingIn(false);
    }
  }, []);

  const logout = useCallback(async () => {
    const refresh = getRefreshToken();
    clearTokens();
    setUser(null);
    setAuthError("");
    if (refresh) {
      try {
        await signassistApi.logout(refresh);
      } catch {
        // Tokens already cleared from memory; best-effort server blacklist.
      }
    }
  }, []);

  const updateDisplayName = useCallback(async (displayName) => {
    const updated = await signassistApi.updateProfile({ display_name: displayName });
    setUser(updated);
    return updated;
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        isAuthenticated: Boolean(user),
        isLoggingIn,
        authError,
        clearAuthError: () => setAuthError(""),
        login,
        logout,
        updateDisplayName,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside an AuthProvider.");
  }
  return ctx;
}
