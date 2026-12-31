import { useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { fetchCurrentWeather, fetchThermalGrid } from "../api.js";
import { mergeCities } from "../cities.js";

const TEMP_COLOR_STOPS = [
  { temp: 0, rgb: [43, 92, 255] },
  { temp: 10, rgb: [46, 196, 182] },
  { temp: 20, rgb: [128, 237, 153] },
  { temp: 30, rgb: [255, 190, 11] },
  { temp: 40, rgb: [251, 86, 7] },
  { temp: 48, rgb: [217, 4, 41] },
];

function tempToRgba(temp) {
  if (temp <= TEMP_COLOR_STOPS[0].temp) {
    return [...TEMP_COLOR_STOPS[0].rgb, 150];
  }
  const last = TEMP_COLOR_STOPS[TEMP_COLOR_STOPS.length - 1];
  if (temp >= last.temp) {
    return [...last.rgb, 150];
  }
  for (let i = 0; i < TEMP_COLOR_STOPS.length - 1; i++) {
    const a = TEMP_COLOR_STOPS[i];
    const b = TEMP_COLOR_STOPS[i + 1];
    if (temp >= a.temp && temp <= b.temp) {
      const t = (temp - a.temp) / (b.temp - a.temp);
      return [
        Math.round(a.rgb[0] + (b.rgb[0] - a.rgb[0]) * t),
        Math.round(a.rgb[1] + (b.rgb[1] - a.rgb[1]) * t),
        Math.round(a.rgb[2] + (b.rgb[2] - a.rgb[2]) * t),
        150,
      ];
    }
  }
  return [255, 190, 11, 150];
}

function renderThermalDataUrl(gridData) {
  const { bounds, rows, cols, points } = gridData;
  if (!bounds || !rows || !cols || !Array.isArray(points) || points.length === 0) {
    return null;
  }

  const width = 160;
  const height = 120;
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    return null;
  }

  const img = ctx.createImageData(width, height);
  const data = img.data;

  const getTemp = (r, c) => {
    const idx = r * cols + c;
    const pt = points[idx];
    return pt && typeof pt.temperature_c === "number" ? pt.temperature_c : null;
  };

  for (let py = 0; py < height; py++) {
    // Top of canvas (py = 0) corresponds to north (row = rows - 1).
    const gy = ((height - 1 - py) / Math.max(1, height - 1)) * (rows - 1);
    const r0 = Math.floor(gy);
    const r1 = Math.min(rows - 1, r0 + 1);
    const ty = gy - r0;

    for (let px = 0; px < width; px++) {
      const gx = (px / Math.max(1, width - 1)) * (cols - 1);
      const c0 = Math.floor(gx);
      const c1 = Math.min(cols - 1, c0 + 1);
      const tx = gx - c0;

      const t00 = getTemp(r0, c0);
      const t01 = getTemp(r0, c1);
      const t10 = getTemp(r1, c0);
      const t11 = getTemp(r1, c1);

      const offset = (py * width + px) * 4;
      if (t00 === null || t01 === null || t10 === null || t11 === null) {
        data[offset + 3] = 0;
        continue;
      }

      const bottom = t00 * (1 - tx) + t01 * tx;
      const top = t10 * (1 - tx) + t11 * tx;
      const temp = bottom * (1 - ty) + top * ty;
      const [r, g, b, a] = tempToRgba(temp);
      data[offset] = r;
      data[offset + 1] = g;
      data[offset + 2] = b;
      data[offset + 3] = a;
    }
  }

  ctx.putImageData(img, 0, 0);
  return canvas.toDataURL();
}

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

export default function MapView({ savedLocations, isActive, focusCityKey, myLocation }) {
  const cities = useMemo(() => mergeCities(savedLocations), [savedLocations]);
  const mapContainerRef = useRef(null);
  const mapRef = useRef(null);
  const markersLayerRef = useRef(null);
  const myLocationLayerRef = useRef(null);
  const thermalOverlayRef = useRef(null);
  const thermalCacheRef = useRef(new Map());
  const thermalAbortRef = useRef(null);
  const thermalTimerRef = useRef(null);
  const thermalRequestRef = useRef(0);
  const clickMarkerRef = useRef(null);
  const markersRequestRef = useRef(0);
  const clickRequestRef = useRef(0);
  const clickAbortRef = useRef(null);

  const [layerMode, setLayerMode] = useState("markers");
  const [markersLoading, setMarkersLoading] = useState(false);
  const [thermalLoading, setThermalLoading] = useState(false);
  const [thermalMeta, setThermalMeta] = useState(null);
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
    const myLocationLayer = L.layerGroup().addTo(map);
    mapRef.current = map;
    markersLayerRef.current = markersLayer;
    myLocationLayerRef.current = myLocationLayer;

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
      thermalAbortRef.current?.abort();
      if (thermalTimerRef.current) {
        clearTimeout(thermalTimerRef.current);
      }
      map.remove();
      mapRef.current = null;
      markersLayerRef.current = null;
      myLocationLayerRef.current = null;
      thermalOverlayRef.current = null;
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
    if (focusCityKey === "my-location" && myLocation) {
      mapRef.current.setView([myLocation.lat, myLocation.lon], 10, { animate: true });
      return;
    }
    const target = cities.find((c) => c.key === focusCityKey);
    if (target) {
      mapRef.current.setView([target.lat, target.lon], 7, { animate: true });
    }
  }, [focusCityKey, cities, myLocation]);

  useEffect(() => {
    const layer = myLocationLayerRef.current;
    if (!layer) {
      return;
    }
    layer.clearLayers();
    if (!myLocation) {
      return;
    }

    if (typeof myLocation.accuracy === "number" && myLocation.accuracy > 0) {
      L.circle([myLocation.lat, myLocation.lon], {
        radius: myLocation.accuracy,
        color: "#0f62fe",
        fillColor: "#0f62fe",
        fillOpacity: 0.12,
        weight: 1,
      }).addTo(layer);
    }

    const marker = L.circleMarker([myLocation.lat, myLocation.lon], {
      radius: 8,
      color: "#ffffff",
      weight: 2,
      fillColor: "#0f62fe",
      fillOpacity: 1,
    }).addTo(layer);

    const accText =
      typeof myLocation.accuracy === "number"
        ? ` (±${Math.round(myLocation.accuracy)} m)`
        : "";
    marker.bindPopup(
      `<div class="map-popup"><div class="map-popup__title">📍 ${escapeHtml(myLocation.name)}</div><div>Loading current weather…${escapeHtml(accText)}</div></div>`
    );

    const controller = new AbortController();
    fetchCurrentWeather(myLocation.lat, myLocation.lon, { signal: controller.signal })
      .then((payload) => {
        marker.setPopupContent(buildPopupHtml(`📍 ${myLocation.name}${accText}`, payload));
      })
      .catch(() => {
        // Keep basic popup on abort/error.
      });

    return () => controller.abort();
  }, [myLocation]);

  useEffect(() => {
    const map = mapRef.current;
    const markersLayer = markersLayerRef.current;
    if (!map || !markersLayer) {
      return;
    }
    if (layerMode === "markers") {
      if (!map.hasLayer(markersLayer)) {
        markersLayer.addTo(map);
      }
      if (thermalOverlayRef.current) {
        thermalOverlayRef.current.remove();
        thermalOverlayRef.current = null;
      }
      thermalAbortRef.current?.abort();
      if (thermalTimerRef.current) {
        clearTimeout(thermalTimerRef.current);
      }
      setThermalLoading(false);
    } else {
      if (map.hasLayer(markersLayer)) {
        map.removeLayer(markersLayer);
      }
    }
  }, [layerMode]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || layerMode !== "thermal") {
      return;
    }

    const loadThermal = () => {
      const b = map.getBounds();
      const south = Math.max(-85, b.getSouth());
      const north = Math.min(85, b.getNorth());
      let west = Math.max(-180, b.getWest());
      let east = Math.min(180, b.getEast());
      if (east - west <= 0) {
        west = -179.9;
        east = 179.9;
      }
      if (south >= north) {
        return;
      }

      const rows = 5;
      const cols = 5;
      const cacheKey = `${south.toFixed(2)},${west.toFixed(2)},${north.toFixed(2)},${east.toFixed(2)},${rows}x${cols}`;

      const applyGrid = (gridData) => {
        const dataUrl = renderThermalDataUrl(gridData);
        if (!dataUrl || !mapRef.current) {
          return;
        }
        const imageBounds = [
          [gridData.bounds.south, gridData.bounds.west],
          [gridData.bounds.north, gridData.bounds.east],
        ];
        if (thermalOverlayRef.current) {
          thermalOverlayRef.current.remove();
        }
        thermalOverlayRef.current = L.imageOverlay(dataUrl, imageBounds, {
          opacity: 1,
          interactive: false,
        }).addTo(mapRef.current);
        setThermalMeta({
          dataTime: gridData.data_time || gridData.fetched_at || "",
          fetchedAt: gridData.fetched_at || "",
        });
      };

      const cached = thermalCacheRef.current.get(cacheKey);
      if (cached) {
        applyGrid(cached);
        return;
      }

      const requestId = ++thermalRequestRef.current;
      thermalAbortRef.current?.abort();
      const controller = new AbortController();
      thermalAbortRef.current = controller;
      setThermalLoading(true);
      setError("");

      fetchThermalGrid({ south, west, north, east, rows, cols }, { signal: controller.signal })
        .then((gridData) => {
          if (thermalRequestRef.current !== requestId) {
            return;
          }
          thermalCacheRef.current.set(cacheKey, gridData);
          applyGrid(gridData);
        })
        .catch((err) => {
          if (err?.name === "AbortError" || thermalRequestRef.current !== requestId) {
            return;
          }
          setError(err.message || "Failed to load thermal temperature grid.");
        })
        .finally(() => {
          if (thermalRequestRef.current === requestId) {
            setThermalLoading(false);
          }
        });
    };

    const scheduleThermalRefresh = () => {
      if (thermalTimerRef.current) {
        clearTimeout(thermalTimerRef.current);
      }
      thermalTimerRef.current = setTimeout(loadThermal, 250);
    };

    loadThermal();
    map.on("moveend", scheduleThermalRefresh);

    return () => {
      map.off("moveend", scheduleThermalRefresh);
      if (thermalTimerRef.current) {
        clearTimeout(thermalTimerRef.current);
      }
      thermalAbortRef.current?.abort();
    };
  }, [layerMode]);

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
        <div className="map-toolbar__left">
          <div className="layer-toggle" role="group" aria-label="Map layer">
            <button
              type="button"
              className={`layer-toggle__btn ${layerMode === "markers" ? "layer-toggle__btn--active" : ""}`}
              aria-pressed={layerMode === "markers"}
              onClick={() => setLayerMode("markers")}
            >
              City markers
            </button>
            <button
              type="button"
              className={`layer-toggle__btn ${layerMode === "thermal" ? "layer-toggle__btn--active" : ""}`}
              aria-pressed={layerMode === "thermal"}
              onClick={() => setLayerMode("thermal")}
            >
              Thermal
            </button>
          </div>
          <p className="map-hint">Click any city marker or anywhere on the map for current weather.</p>
        </div>

        {(markersLoading || thermalLoading || pointLoading) && (
          <span className="map-status" role="status">
            {pointLoading
              ? "Fetching point weather…"
              : thermalLoading
                ? "Loading thermal grid…"
                : "Loading city temperatures…"}
          </span>
        )}
      </div>

      {error && (
        <div className="error-banner" role="alert">
          {error}
        </div>
      )}

      <div className="map-stage">
        <div ref={mapContainerRef} className="leaflet-map-container" aria-label="Weather map" />

        {layerMode === "thermal" && (
          <aside className="thermal-legend" aria-label="Temperature legend">
            <div className="thermal-legend__title">2 m Air Temperature (°C)</div>
            <div className="thermal-legend__bar" aria-hidden="true" />
            <div className="thermal-legend__ticks">
              <span>0°C</span>
              <span>15°C</span>
              <span>30°C</span>
              <span>45°C+</span>
            </div>
            {thermalMeta?.dataTime && (
              <div className="thermal-legend__time">Data time: {thermalMeta.dataTime}</div>
            )}
            <div className="thermal-legend__note">
              Interpolated from model data, not satellite thermal imagery
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
