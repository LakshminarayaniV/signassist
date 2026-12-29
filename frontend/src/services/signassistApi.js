import { apiRequest, createIdempotencyKey } from "./apiClient";

export const ACTION_TYPE_OPTIONS = [
  {
    value: "cursor_move",
    label: "Cursor Move",
    paramPlaceholder: "Optional pointer sensitivity preset (e.g. default)",
  },
  {
    value: "mouse_click",
    label: "Mouse Click",
    paramPlaceholder: "e.g. left_click, right_click, double_click, scroll_up",
  },
  {
    value: "volume_control",
    label: "Volume Control",
    paramPlaceholder: "e.g. volume_up, volume_down, mute",
  },
  {
    value: "keyboard_shortcut",
    label: "Keyboard Shortcut",
    paramPlaceholder: "e.g. ctrl+c, ctrl+v, alt+tab, ctrl+t",
  },
  {
    value: "launch_app",
    label: "Launch Application",
    paramPlaceholder: "e.g. chrome, vscode, calculator, explorer",
  },
  {
    value: "none",
    label: "No Action (Disabled)",
    paramPlaceholder: "Leave blank",
  },
];

export const ACTION_TYPE_LABELS = Object.fromEntries(
  ACTION_TYPE_OPTIONS.map((opt) => [opt.value, opt.label])
);

export const signassistApi = {
  // Authentication
  login(email, password) {
    return apiRequest("/api/v1/auth/token/", {
      method: "POST",
      body: { email: String(email || "").trim(), password },
      auth: false,
    });
  },

  logout(refreshToken) {
    return apiRequest("/api/v1/auth/token/blacklist/", {
      method: "POST",
      body: { refresh: refreshToken },
      auth: false,
    });
  },

  // User profile & settings
  getProfile() {
    return apiRequest("/api/v1/accounts/me/");
  },

  getSettings() {
    return apiRequest("/api/v1/accounts/settings/");
  },

  updateSettings(data) {
    return apiRequest("/api/v1/accounts/settings/", {
      method: "PATCH",
      body: data,
    });
  },

  updateProfile(data) {
    return apiRequest("/api/v1/accounts/me/", {
      method: "PATCH",
      body: data,
    });
  },

  changePassword(current_password, new_password) {
    return apiRequest("/api/v1/accounts/change-password/", {
      method: "POST",
      body: { current_password, new_password },
    });
  },

  register(payload) {
    return apiRequest("/api/v1/accounts/register/", {
      method: "POST",
      body: payload,
      auth: false,
    });
  },

  verifyEmail(token) {
    return apiRequest("/api/v1/accounts/verify-email/", {
      method: "POST",
      body: { token },
      auth: false,
    });
  },

  resendVerification(email) {
    return apiRequest("/api/v1/accounts/resend-verification/", {
      method: "POST",
      body: { email },
      auth: false,
    });
  },

  forgotPassword(email) {
    return apiRequest("/api/v1/accounts/forgot-password/", {
      method: "POST",
      body: { email },
      auth: false,
    });
  },

  resetPassword(token, new_password) {
    return apiRequest("/api/v1/accounts/reset-password/", {
      method: "POST",
      body: { token, new_password },
      auth: false,
    });
  },

  // Gestures
  listGestures(page = 1) {
    return apiRequest(`/api/v1/gestures/?page=${encodeURIComponent(page)}`);
  },

  createGesture(payload) {
    return apiRequest("/api/v1/gestures/", {
      method: "POST",
      body: payload,
      idempotencyKey: createIdempotencyKey(),
    });
  },

  updateGesture(id, payload) {
    return apiRequest(`/api/v1/gestures/${id}/`, {
      method: "PATCH",
      body: payload,
      idempotencyKey: createIdempotencyKey(),
    });
  },

  deleteGesture(id) {
    return apiRequest(`/api/v1/gestures/${id}/`, {
      method: "DELETE",
      idempotencyKey: createIdempotencyKey(),
    });
  },

  listGestureSamples(gestureId, page = 1) {
    return apiRequest(
      `/api/v1/gestures/${gestureId}/samples/?page=${encodeURIComponent(page)}`
    );
  },

  // Gesture mappings
  listMappings(page = 1) {
    return apiRequest(`/api/v1/gestures/mappings/?page=${encodeURIComponent(page)}`);
  },

  createMapping(payload) {
    return apiRequest("/api/v1/gestures/mappings/", {
      method: "POST",
      body: payload,
      idempotencyKey: createIdempotencyKey(),
    });
  },

  updateMapping(id, payload) {
    return apiRequest(`/api/v1/gestures/mappings/${id}/`, {
      method: "PATCH",
      body: payload,
      idempotencyKey: createIdempotencyKey(),
    });
  },

  deleteMapping(id) {
    return apiRequest(`/api/v1/gestures/mappings/${id}/`, {
      method: "DELETE",
      idempotencyKey: createIdempotencyKey(),
    });
  },

  // Devices
  listDevices(page = 1) {
    return apiRequest(`/api/v1/devices/?page=${encodeURIComponent(page)}`);
  },

  updateDevice(id, payload) {
    return apiRequest(`/api/v1/devices/${id}/`, {
      method: "PATCH",
      body: payload,
      idempotencyKey: createIdempotencyKey(),
    });
  },

  revokeDevice(id) {
    return apiRequest(`/api/v1/devices/${id}/revoke/`, {
      method: "POST",
      body: {},
      idempotencyKey: createIdempotencyKey(),
    });
  },

  // Model artifacts
  listModelArtifacts(page = 1) {
    return apiRequest(`/api/v1/model-artifacts/?page=${encodeURIComponent(page)}`);
  },

  getActiveModelArtifact() {
    return apiRequest("/api/v1/model-artifacts/active/");
  },

  validateModelArtifact(id) {
    return apiRequest(`/api/v1/model-artifacts/${id}/validate/`, {
      method: "POST",
      body: {},
      idempotencyKey: createIdempotencyKey(),
    });
  },

  activateModelArtifact(id) {
    return apiRequest(`/api/v1/model-artifacts/${id}/activate/`, {
      method: "POST",
      body: {},
      idempotencyKey: createIdempotencyKey(),
    });
  },

  // Activity History
  listActivities(params = {}) {
    const query = new URLSearchParams();
    Object.entries(params || {}).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") {
        query.set(k, String(v));
      }
    });
    const qs = query.toString();
    return apiRequest(`/api/v1/activities/${qs ? `?${qs}` : ""}`);
  },
};
