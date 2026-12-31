export const DEFAULT_CITIES = [
  { id: "default-pune", name: "Pune", state: "Maharashtra", country: "India", lat: 18.5204, lon: 73.8567, timezone: "Asia/Kolkata" },
  { id: "default-mumbai", name: "Mumbai", state: "Maharashtra", country: "India", lat: 19.076, lon: 72.8777, timezone: "Asia/Kolkata" },
  { id: "default-delhi", name: "Delhi", state: "Delhi", country: "India", lat: 28.6139, lon: 77.209, timezone: "Asia/Kolkata" },
  { id: "default-bengaluru", name: "Bengaluru", state: "Karnataka", country: "India", lat: 12.9716, lon: 77.5946, timezone: "Asia/Kolkata" },
  { id: "default-chennai", name: "Chennai", state: "Tamil Nadu", country: "India", lat: 13.0827, lon: 80.2707, timezone: "Asia/Kolkata" },
  { id: "default-kolkata", name: "Kolkata", state: "West Bengal", country: "India", lat: 22.5726, lon: 88.3639, timezone: "Asia/Kolkata" },
  { id: "default-hyderabad", name: "Hyderabad", state: "Telangana", country: "India", lat: 17.385, lon: 78.4867, timezone: "Asia/Kolkata" },
  { id: "default-nashik", name: "Nashik", state: "Maharashtra", country: "India", lat: 19.9975, lon: 73.7898, timezone: "Asia/Kolkata" },
];

export function mergeCities(savedLocations) {
  const merged = [];
  const seenCoords = new Set();

  for (const loc of savedLocations || []) {
    if (typeof loc.lat !== "number" || typeof loc.lon !== "number") {
      continue;
    }
    const key = `${loc.lat.toFixed(2)},${loc.lon.toFixed(2)}`;
    seenCoords.add(key);
    merged.push({
      key: `saved-${loc.id}`,
      name: loc.name,
      state: loc.state || "",
      country: loc.country || "",
      lat: loc.lat,
      lon: loc.lon,
      timezone: loc.timezone || "Asia/Kolkata",
      isSaved: true,
    });
  }

  for (const city of DEFAULT_CITIES) {
    const key = `${city.lat.toFixed(2)},${city.lon.toFixed(2)}`;
    if (seenCoords.has(key)) {
      continue;
    }
    seenCoords.add(key);
    merged.push({
      key: city.id,
      name: city.name,
      state: city.state,
      country: city.country,
      lat: city.lat,
      lon: city.lon,
      timezone: city.timezone || "Asia/Kolkata",
      isSaved: false,
    });
  }

  return merged;
}
