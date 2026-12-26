import { useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { fetchCurrentWeather } from "../api.js";
import { mergeCities } from "../cities.js";

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatVal(val, unit = "", digits = 1) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) {
    return "—";
  }
  const num = Number(val);
  const str = Number.isInteger(num) ? String(num) : num.toFixed(digits);
  return unit ? `${str} ${unit}` : str;
}

function buildPopupHtml(title, payload) {
  const current = payload?.current || {};
  return `
    <div class="map-popup">
      <div class="map-popup__title">${escapeHtml(title)}</div>
      <div class="map-popup__temp">${escapeHtml(formatVal(current.temperature_c, "°C"))}</div>
      <div class="map-popup__desc">${escapeHtml(current.weather_description || "Current weather")}</div>
      <dl class="map-popup__grid">
        <div><dt>Feels like</dt><dd>${escapeHtml(formatVal(current.feels_like_c, "°C"))}</dd></div>
        <div><dt>Humidity</dt><dd>${escapeHtml(formatVal(current.humidity_pct, "%", 0))}</dd></div>
        <div><dt>Wind</dt><dd>${escapeHtml(formatVal(current.wind_speed_kmh, "km/h"))}</dd></div>
        <div><dt>Rain</dt><dd>${escapeHtml(formatVal(current.rain_mm ?? current.precipitation_mm, "mm"))}</dd></div>
        <div><dt>UV</dt><dd>${escapeHtml(formatVal(current.uv_index, ""))}</dd></div>
      </dl>
      ${payload?.fetched_at ? `<div class="map-popup__meta">${escapeHtml(payload.fetched_at)}</div>` : ""}
    </div>
  `;
}

function createTempIcon(name, temp) {
  const tempLabel = temp !== undefined && temp !== null ? `${Math.round(temp)}°` : "…";
  return L.divIcon({
    className: "temp-marker-wrapper",
    html: `<div class="temp-marker"><span class="temp-marker__temp">${escapeHtml(tempLabel)}</span><span class="temp-marker__name">${escapeHtml(name)}</span></div>`,
    iconSize: null,
    iconAnchor: [32, 16],
    popupAnchor: [0, -18],
  });
}

export default function MapView({ savedLocations, isActive, focusCityKey }) {
  const cities = useMemo(() => mergeCities(savedLocations), [savedLocations]);
  const mapContainerRef = useRef(null);
  const mapRef = useRef(null);
  const markersLayerRef = useRef(null);
  const clickMarkerRef = useRef(null);
  const markersRequestRef = useRef(0);
  const clickRequestRef = useRef(0);
  const clickAbortRef = useRef(null);

  const [markersLoading, setMarkersLoading] = useState(false);
  const [pointLoading, setPointLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!mapContainerRef.current || mapRef.current) {
      return;
    }

    const map = L.map(mapContainerRef.current, {
      center: [21.5, 78.9],
      zoom: 5,
      zoomControl: true,
    });

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 18,
    }).addTo(map);

    const markersLayer = L.layerGroup().addTo(map);
    mapRef.current = map;
    markersLayerRef.current = markersLayer;

    map.on("click", (event) => {
      const { lat, lng } = event.latlng;
      const requestId = ++clickRequestRef.current;
      clickAbortRef.current?.abort();
      const controller = new AbortController();
      clickAbortRef.current = controller;

      setPointLoading(true);
      setError("");

      if (clickMarkerRef.current) {
        clickMarkerRef.current.remove();
      }

      const marker = L.circleMarker([lat, lng], {
        radius: 7,
        color: "#0f62fe",
        fillColor: "#0f62fe",
        fillOpacity: 0.85,
      }).addTo(map);
      marker
        .bindPopup(
          `<div class="map-popup"><div class="map-popup__title">Selected Point</div><div>Loading current weather…</div></div>`
        )
        .openPopup();
      clickMarkerRef.current = marker;

      const label = `Point (${lat.toFixed(2)}, ${lng.toFixed(2)})`;
      fetchCurrentWeather(lat, lng, { signal: controller.signal })
        .then((payload) => {
          if (clickRequestRef.current !== requestId) {
            return;
          }
          marker.setPopupContent(buildPopupHtml(label, payload));
        })
        .catch((err) => {
          if (err?.name === "AbortError" || clickRequestRef.current !== requestId) {
            return;
          }
          const msg = err.message || "Could not load weather for this point.";
          setError(msg);
          marker.setPopupContent(
            `<div class="map-popup"><div class="map-popup__title">${escapeHtml(label)}</div><div class="map-popup__error">${escapeHtml(msg)}</div></div>`
          );
        })
        .finally(() => {
          if (clickRequestRef.current === requestId) {
            setPointLoading(false);
          }
        });
    });

    return () => {
      clickAbortRef.current?.abort();
      map.remove();
      mapRef.current = null;
      markersLayerRef.current = null;
      clickMarkerRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (isActive && mapRef.current) {
      const id = requestAnimationFrame(() => {
        mapRef.current?.invalidateSize();
      });
      return () => cancelAnimationFrame(id);
    }
  }, [isActive]);

  useEffect(() => {
    if (!focusCityKey || !mapRef.current) {
      return;
    }
    const target = cities.find((c) => c.key === focusCityKey);
    if (target) {
      mapRef.current.setView([target.lat, target.lon], 7, { animate: true });
    }
  }, [focusCityKey, cities]);

  useEffect(() => {
    const layer = markersLayerRef.current;
    if (!layer) {
      return;
    }

    const requestId = ++markersRequestRef.current;
    const controller = new AbortController();
    setMarkersLoading(true);
    setError("");
    layer.clearLayers();

    const cityMarkers = cities.map((city) => {
      const marker = L.marker([city.lat, city.lon], {
        icon: createTempIcon(city.name, null),
      }).addTo(layer);
      marker.bindPopup(
        `<div class="map-popup"><div class="map-popup__title">${escapeHtml(city.name)}</div><div>Loading…</div></div>`
      );
      return { city, marker };
    });

    Promise.allSettled(
      cityMarkers.map(async ({ city, marker }) => {
        const payload = await fetchCurrentWeather(city.lat, city.lon, {
          signal: controller.signal,
        });
        if (markersRequestRef.current !== requestId) {
          return;
        }
        const temp = payload?.current?.temperature_c;
        marker.setIcon(createTempIcon(city.name, temp));
        marker.setPopupContent(buildPopupHtml(city.name, payload));
      })
    )
      .then((results) => {
        if (markersRequestRef.current !== requestId) {
          return;
        }
        const failed = results.filter((r) => r.status === "rejected" && r.reason?.name !== "AbortError");
        if (failed.length === cityMarkers.length && cityMarkers.length > 0) {
          setError("Failed to load weather markers.");
        }
      })
      .finally(() => {
        if (markersRequestRef.current === requestId) {
          setMarkersLoading(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [cities]);

  return (
    <div className="map-view">
      <div className="map-toolbar">
        <p className="map-hint">Click any city marker or anywhere on the map for current weather.</p>
        {(markersLoading || pointLoading) && (
          <span className="map-status" role="status">
            {pointLoading ? "Fetching point weather…" : "Loading city temperatures…"}
          </span>
        )}
      </div>

      {error && (
        <div className="error-banner" role="alert">
          {error}
        </div>
      )}

      <div ref={mapContainerRef} className="leaflet-map-container" aria-label="Weather map" />
    </div>
  );
}
