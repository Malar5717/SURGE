const BASE = "/api";

async function getJson(path) {
  const response = await fetch(`${BASE}${path}`);
  if (!response.ok) {
    const error = new Error(`GET ${path} failed with ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

async function sendJson(path, body) {
  const response = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return null;

  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(`POST ${path} failed with ${response.status}`);
    error.status = response.status;
    error.body = data;
    throw error;
  }
  return data;
}

export function fetchCategories() {
  return getJson("/categories");
}

export function fetchIncidents({ minLat, maxLat, minLng, maxLng }) {
  const params = new URLSearchParams({
    min_lat: minLat,
    max_lat: maxLat,
    min_lng: minLng,
    max_lng: maxLng,
  });
  return getJson(`/incidents?${params.toString()}`);
}

export function fetchCandidates({ category, lat, lng, accuracyM }) {
  const params = new URLSearchParams({
    category,
    lat,
    lng,
    accuracy_m: accuracyM,
  });
  return getJson(`/incidents/candidates?${params.toString()}`);
}

export async function createIncident(formData) {
  const response = await fetch(`${BASE}/incidents`, {
    method: "POST",
    body: formData,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(`POST /incidents failed with ${response.status}`);
    error.status = response.status;
    error.body = data;
    throw error;
  }
  return data;
}

export async function addEvidence(incidentId, formData) {
  const response = await fetch(`${BASE}/incidents/${incidentId}/evidence`, {
    method: "POST",
    body: formData,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(
      `POST /incidents/${incidentId}/evidence failed with ${response.status}`,
    );
    error.status = response.status;
    error.body = data;
    throw error;
  }
  return data;
}

export async function createArticle(incidentId, body) {
  const response = await fetch(`${BASE}/incidents/${incidentId}/events`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(
      `POST /incidents/${incidentId}/events failed with ${response.status}`,
    );
    error.status = response.status;
    error.body = data;
    throw error;
  }
  return data;
}

export function createNote(incidentId, note) {
  return createArticle(incidentId, { type: "note", note });
}

export function fetchIncident(id) {
  return getJson(`/incidents/${id}`);
}

export function fetchLinks({ minLat, maxLat, minLng, maxLng }) {
  const params = new URLSearchParams({
    min_lat: minLat,
    max_lat: maxLat,
    min_lng: minLng,
    max_lng: maxLng,
  });
  return getJson(`/links?${params.toString()}`);
}

export async function fetchMe() {
  const response = await fetch(`${BASE}/auth/me`);
  if (response.status === 401) return null;
  if (!response.ok) {
    throw new Error(`GET /auth/me failed with ${response.status}`);
  }
  return response.json();
}

export function signup(handle, password) {
  return sendJson("/auth/signup", { handle, password });
}

export function login(handle, password) {
  return sendJson("/auth/login", { handle, password });
}

export function logout() {
  return sendJson("/auth/logout");
}

export function createReport(targetType, targetId, reason, detail) {
  return sendJson("/reports", {
    target_type: targetType,
    target_id: targetId,
    reason,
    detail: detail || undefined,
  });
}

export function fetchPublicConfig() {
  return getJson("/health");
}

export function fetchModReports() {
  return getJson("/mod/reports?status=open");
}

export function hideContent(targetType, targetId, reason, note) {
  return sendJson("/mod/hide", {
    target_type: targetType,
    target_id: targetId,
    reason,
    note: note || undefined,
  });
}

export function restoreContent(targetType, targetId, note) {
  return sendJson("/mod/restore", {
    target_type: targetType,
    target_id: targetId,
    note: note || undefined,
  });
}

export function dismissReport(reportId, note) {
  return sendJson(`/mod/reports/${reportId}/dismiss`, {
    note: note || undefined,
  });
}

export function banUser(handle, reason, note) {
  return sendJson(`/mod/users/${encodeURIComponent(handle)}/ban`, {
    reason,
    note: note || undefined,
  });
}

export function unbanUser(handle, reason, note) {
  return sendJson(`/mod/users/${encodeURIComponent(handle)}/unban`, {
    reason,
    note: note || undefined,
  });
}

export function fetchModLog() {
  return getJson("/mod/log");
}
