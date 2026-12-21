// Ephemeral in-memory JWT store. Tokens intentionally live only in JS memory
// and are never persisted to localStorage, sessionStorage, or cookies.
let memoryTokens = {
  access: null,
  refresh: null,
};

export function getAccessToken() {
  return memoryTokens.access;
}

export function getRefreshToken() {
  return memoryTokens.refresh;
}

export function setTokens(access, refresh) {
  memoryTokens = {
    access: access || null,
    refresh: refresh !== undefined ? refresh : memoryTokens.refresh,
  };
}

export function clearTokens() {
  memoryTokens = {
    access: null,
    refresh: null,
  };
}

export function hasSessionTokens() {
  return Boolean(memoryTokens.access || memoryTokens.refresh);
}
