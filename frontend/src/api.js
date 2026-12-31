const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api";

async function parseJsonOrThrow(response) {
  if (response.status === 204) {
    return null;
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = data.detail || data.error || `Request failed (${response.status})`;
    throw new Error(message);
  }
  return data;
}

export async function sendChatMessage(sessionId, message, defaultLocation = null) {
  const body = { session_id: sessionId, message };
  if (defaultLocation && typeof defaultLocation.lat === "number" && typeof defaultLocation.lon === "number") {
    body.default_location = {
      name: defaultLocation.name || null,
      lat: defaultLocation.lat,
      lon: defaultLocation.lon,
      timezone: defaultLocation.timezone || null,
    };
  }
  const response = await fetch(`${API_BASE}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return parseJsonOrThrow(response);
}

export async function fetchChatHistory(sessionId) {
  const response = await fetch(`${API_BASE}/chat/${encodeURIComponent(sessionId)}`);
  return parseJsonOrThrow(response);
}

export async function fetchLocations() {
  const response = await fetch(`${API_BASE}/locations`);
  return parseJsonOrThrow(response);
}

export async function saveLocation(name) {
  const response = await fetch(`${API_BASE}/locations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  return parseJsonOrThrow(response);
}

export async function deleteLocation(id) {
  const response = await fetch(`${API_BASE}/locations/${id}`, {
    method: "DELETE",
  });
  return parseJsonOrThrow(response);
}

export async function fetchDashboard(lat, lon, { signal } = {}) {
  const params = new URLSearchParams({
    lat: String(lat),
    lon: String(lon),
  });
  const response = await fetch(`${API_BASE}/dashboard?${params.toString()}`, { signal });
  return parseJsonOrThrow(response);
}

export async function fetchCurrentWeather(lat, lon, { signal } = {}) {
  const params = new URLSearchParams({
    lat: String(lat),
    lon: String(lon),
  });
  const response = await fetch(`${API_BASE}/current?${params.toString()}`, { signal });
  return parseJsonOrThrow(response);
}

export async function fetchAlerts(lat, lon, { signal } = {}) {
  const params = new URLSearchParams({
    lat: String(lat),
    lon: String(lon),
  });
  const response = await fetch(`${API_BASE}/alerts?${params.toString()}`, { signal });
  return parseJsonOrThrow(response);
}

export async function reverseGeocode(lat, lon, { signal } = {}) {
  const params = new URLSearchParams({
    lat: String(lat),
    lon: String(lon),
  });
  const response = await fetch(`${API_BASE}/geocode/reverse?${params.toString()}`, { signal });
  return parseJsonOrThrow(response);
}

export async function fetchThermalGrid({ south, west, north, east, rows = 5, cols = 5 }, { signal } = {}) {
  const params = new URLSearchParams({
    south: String(south),
    west: String(west),
    north: String(north),
    east: String(east),
    rows: String(rows),
    cols: String(cols),
  });
  const response = await fetch(`${API_BASE}/thermal-grid?${params.toString()}`, { signal });
  return parseJsonOrThrow(response);
}

export async function fetchTasks({ signal } = {}) {
  const response = await fetch(`${API_BASE}/tasks`, { signal });
  return parseJsonOrThrow(response);
}

export async function createTask(payload) {
  const response = await fetch(`${API_BASE}/tasks`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow(response);
}

export async function updateTask(id, payload) {
  const response = await fetch(`${API_BASE}/tasks/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow(response);
}

export async function deleteTask(id) {
  const response = await fetch(`${API_BASE}/tasks/${id}`, {
    method: "DELETE",
  });
  return parseJsonOrThrow(response);
}
