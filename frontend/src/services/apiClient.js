import {
  clearTokens,
  getAccessToken,
  getRefreshToken,
  setTokens,
} from "./tokenStore";

export class ApiError extends Error {
  constructor(message, { status = 0, fieldErrors = null, data = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.fieldErrors = fieldErrors;
    this.data = data;
  }
}

export function getApiBaseUrl() {
  const configured =
    (typeof import.meta !== "undefined" &&
      import.meta.env &&
      import.meta.env.VITE_API_BASE_URL) ||
    "http://127.0.0.1:8000";
  const cleaned = String(configured).trim().replace(/\/+$/, "");
  const isProdBuild =
    typeof import.meta !== "undefined" && Boolean(import.meta.env?.PROD);
  if (isProdBuild && /^http:\/\//i.test(cleaned)) {
    const isLocal = /^http:\/\/(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/i.test(
      cleaned
    );
    if (!isLocal) {
      throw new ApiError(
        "Production API base URL must use HTTPS.",
        { status: 0 }
      );
    }
  }
  return cleaned;
}

export function formatApiError(data, statusCode) {
  if (!data) {
    if (statusCode === 401) {
      return "Invalid credentials or expired session. Please sign in.";
    }
    if (statusCode === 403) {
      return "You do not have permission to perform this action.";
    }
    if (statusCode === 404) {
      return "The requested resource was not found.";
    }
    return `Request failed (HTTP ${statusCode || "network error"}).`;
  }

  if (typeof data === "string") {
    return data;
  }

  if (typeof data.detail === "string") {
    return data.detail;
  }

  if (Array.isArray(data.non_field_errors) && data.non_field_errors.length > 0) {
    return String(data.non_field_errors[0]);
  }

  const messages = [];
  for (const [field, val] of Object.entries(data)) {
    if (Array.isArray(val) && val.length > 0) {
      messages.push(`${field}: ${val[0]}`);
    } else if (typeof val === "string") {
      messages.push(`${field}: ${val}`);
    }
  }
  if (messages.length > 0) {
    return messages.join(" ");
  }

  return `Request failed (HTTP ${statusCode}).`;
}

export function createIdempotencyKey() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `sa-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

let unauthorizedHandler = null;
let inflightRefreshPromise = null;

export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = typeof fn === "function" ? fn : null;
}

export function resetApiClientState() {
  inflightRefreshPromise = null;
}

async function safeParseJson(response) {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    const contentType = response.headers?.get?.("content-type") || "";
    const trimmed = text.trim().toLowerCase();
    const looksLikeHtml =
      contentType.includes("text/html") ||
      trimmed.startsWith("<!doctype") ||
      trimmed.startsWith("<html") ||
      trimmed.startsWith("<head") ||
      trimmed.startsWith("<body");
    if (looksLikeHtml) {
      return {
        detail: "Server returned an unexpected response. Please try again shortly.",
      };
    }
    return { detail: text.slice(0, 300) };
  }
}

export async function refreshAccessToken() {
  const refresh = getRefreshToken();
  if (!refresh) {
    clearTokens();
    return null;
  }

  if (!inflightRefreshPromise) {
    inflightRefreshPromise = (async () => {
      try {
        const res = await fetch(`${getApiBaseUrl()}/api/v1/auth/token/refresh/`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ refresh }),
        });

        const payload = await safeParseJson(res);
        if (!res.ok || !payload?.access) {
          clearTokens();
          return null;
        }
        setTokens(payload.access, payload.refresh || refresh);
        return payload.access;
      } catch {
        clearTokens();
        return null;
      } finally {
        inflightRefreshPromise = null;
      }
    })();
  }

  return inflightRefreshPromise;
}

export async function apiRequest(
  path,
  {
    method = "GET",
    body = undefined,
    auth = true,
    skipAuth = false,
    idempotencyKey = undefined,
    retryOnAuth = true,
  } = {}
) {
  const requiresAuth = auth && !skipAuth;
  const url = `${getApiBaseUrl()}${path}`;
  const headers = {};

  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  if (idempotencyKey) {
    headers["X-Idempotency-Key"] = idempotencyKey;
  }

  if (requiresAuth) {
    const access = getAccessToken();
    if (!access) {
      throw new ApiError("Authentication required. Please sign in.", { status: 401 });
    }
    headers["Authorization"] = `Bearer ${access}`;
  }

  let response;
  try {
    response = await fetch(url, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(
      "Unable to reach the SignAssist backend server. Check that the API is running and reachable.",
      { status: 0 }
    );
  }

  if (response.status === 401 && requiresAuth && retryOnAuth && getRefreshToken()) {
    const freshAccess = await refreshAccessToken();
    if (freshAccess) {
      return apiRequest(path, {
        method,
        body,
        auth,
        skipAuth,
        idempotencyKey,
        retryOnAuth: false,
      });
    }
    clearTokens();
    if (unauthorizedHandler) {
      unauthorizedHandler("Your session has expired. Please sign in again.");
    }
    throw new ApiError("Your session has expired. Please sign in again.", { status: 401 });
  }

  const data = await safeParseJson(response);

  if (!response.ok) {
    throw new ApiError(formatApiError(data, response.status), {
      status: response.status,
      fieldErrors: data && typeof data === "object" ? data : null,
      data,
    });
  }

  return data;
}
