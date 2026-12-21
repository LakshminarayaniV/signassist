export function formatDateTime(isoString, fallback = "—") {
  if (!isoString) return fallback;
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return String(isoString);
  return dt.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function extractResults(paginatedOrList) {
  if (Array.isArray(paginatedOrList)) return paginatedOrList;
  if (paginatedOrList && Array.isArray(paginatedOrList.results)) {
    return paginatedOrList.results;
  }
  return [];
}
