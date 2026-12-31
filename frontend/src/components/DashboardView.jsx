import { useEffect, useMemo, useRef, useState } from "react";
import { fetchAlerts, fetchDashboard } from "../api.js";
import { mergeCities } from "../cities.js";
import DashboardCharts from "./DashboardCharts.jsx";

const ALERT_TYPE_LABELS = {
  heavy_rain: "Heavy Rain",
  heatwave: "Heatwave",
  strong_wind: "Strong Wind",
  poor_aqi: "Poor AQI",
};

function formatNumber(value, unit = "", digits = 1) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "—";
  }
  const num = Number(value);
  const formatted = Number.isInteger(num) ? String(num) : num.toFixed(digits);
  return unit ? `${formatted} ${unit}` : formatted;
}

function formatHourLabel(isoString) {
  if (!isoString) {
    return "—";
  }
  const parts = isoString.split("T");
  return parts[1] ? parts[1].slice(0, 5) : isoString;
}

function formatDayLabel(dateStr) {
  if (!dateStr) {
    return "—";
  }
  const parsed = new Date(`${dateStr}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) {
    return dateStr;
  }
  return parsed.toLocaleDateString("en-IN", {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
}

function getNext12Hours(hourly, currentTime) {
  if (!Array.isArray(hourly) || hourly.length === 0) {
    return [];
  }
  if (!currentTime) {
    return hourly.slice(0, 12);
  }
  const currentHourPrefix = currentTime.slice(0, 13);
  const startIndex = hourly.findIndex((item) => (item.time || "").slice(0, 13) >= currentHourPrefix);
  if (startIndex === -1) {
    return hourly.slice(0, 12);
  }
  return hourly.slice(startIndex, startIndex + 12);
}

export default function DashboardView({
  savedLocations,
  selectedCityKey,
  onSelectCityKey,
  myLocation,
  onUseMyLocation,
  geoLoading,
  geoError,
}) {
  const cities = useMemo(() => mergeCities(savedLocations), [savedLocations]);
  const selectedCity = useMemo(() => {
    if (selectedCityKey === "my-location" && myLocation) {
      return {
        key: "my-location",
        name: myLocation.name,
        state: myLocation.state,
        country: myLocation.country,
        lat: myLocation.lat,
        lon: myLocation.lon,
        accuracy: myLocation.accuracy,
        reverseFailed: myLocation.reverseFailed,
        isMyLocation: true,
      };
    }
    if (!selectedCityKey) {
      return null;
    }
    return cities.find((c) => c.key === selectedCityKey) || null;
  }, [cities, selectedCityKey, myLocation]);

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [retryToken, setRetryToken] = useState(0);
  const requestIdRef = useRef(0);

  const [alertsData, setAlertsData] = useState(null);
  const [alertsLoading, setAlertsLoading] = useState(false);
  const [alertsError, setAlertsError] = useState("");
  const [alertsRetryToken, setAlertsRetryToken] = useState(0);
  const alertsRequestIdRef = useRef(0);

  useEffect(() => {
    if (!selectedCity) {
      return;
    }

    const requestId = ++requestIdRef.current;
    const controller = new AbortController();
    setLoading(true);
    setError("");

    fetchDashboard(selectedCity.lat, selectedCity.lon, { signal: controller.signal })
      .then((payload) => {
        if (requestIdRef.current !== requestId) {
          return;
        }
        setData(payload);
      })
      .catch((err) => {
        if (err?.name === "AbortError" || requestIdRef.current !== requestId) {
          return;
        }
        setError(err.message || "Failed to load weather dashboard.");
      })
      .finally(() => {
        if (requestIdRef.current === requestId) {
          setLoading(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [selectedCity?.lat, selectedCity?.lon, retryToken]);

  useEffect(() => {
    if (!selectedCity) {
      return;
    }

    const requestId = ++alertsRequestIdRef.current;
    const controller = new AbortController();
    setAlertsLoading(true);
    setAlertsError("");

    fetchAlerts(selectedCity.lat, selectedCity.lon, { signal: controller.signal })
      .then((payload) => {
        if (alertsRequestIdRef.current !== requestId) {
          return;
        }
        setAlertsData(payload);
      })
      .catch((err) => {
        if (err?.name === "AbortError" || alertsRequestIdRef.current !== requestId) {
          return;
        }
        setAlertsData(null);
        setAlertsError(err.message || "Failed to load weather advisories.");
      })
      .finally(() => {
        if (alertsRequestIdRef.current === requestId) {
          setAlertsLoading(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [selectedCity?.lat, selectedCity?.lon, alertsRetryToken]);

  const current = data?.current || {};
  const air = data?.air;
  const next12Hours = useMemo(
    () => getNext12Hours(data?.hourly, current.time),
    [data?.hourly, current.time]
  );
  const daily = data?.daily || [];
  const todayForecast = daily[0] || null;

  return (
    <div className="dashboard-view">
      <div className="dashboard-toolbar">
        <div className="city-selector">
          <label htmlFor="dashboard-city-select" className="city-selector__label">
            City
          </label>
          <select
            id="dashboard-city-select"
            className="city-selector__select"
            value={selectedCity?.key || ""}
            onChange={(e) => onSelectCityKey(e.target.value)}
          >
            <option value="">Pick a city…</option>
            {myLocation && (
              <option value="my-location">📍 My location ({myLocation.name})</option>
            )}
            {cities.map((city) => (
              <option key={city.key} value={city.key}>
                {city.name}
                {city.state ? `, ${city.state}` : ""}
                {city.isSaved ? " (Saved)" : ""}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn-secondary"
            onClick={onUseMyLocation}
            disabled={geoLoading}
          >
            {geoLoading ? "Locating…" : "Use my location"}
          </button>
        </div>

        {data?.fetched_at && (
          <p className="dashboard-meta">
            {data.source || "Open-Meteo"} · {data.fetched_at}
          </p>
        )}
      </div>

      {!selectedCity && !loading && (
        <div className="welcome-card dashboard-empty-card">
          <h2>No location selected</h2>
          <p>
            {geoError
              ? "Location access is unavailable. Pick a city from the dropdown above to view weather and AQI."
              : "Click \"Use my location\" for local weather and AQI, or pick a city from the dropdown above."}
          </p>
        </div>
      )}

      {loading && (
        <div className="status-banner" role="status">
          Loading weather dashboard for {selectedCity?.name}…
        </div>
      )}

      {error && (
        <div className="error-banner dashboard-error" role="alert">
          <span>{error}</span>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => setRetryToken((t) => t + 1)}
          >
            Retry
          </button>
        </div>
      )}

      {selectedCity && (
        <section className="dashboard-section alerts-section" aria-labelledby="alerts-heading">
        <div className="alerts-header">
          <h3 id="alerts-heading" className="dashboard-section__title">
            Weather &amp; AQI Advisories
          </h3>
          <span className="alerts-disclaimer">
            Automated advisory, not an official IMD warning
          </span>
        </div>

        {alertsLoading && (
          <div className="status-banner" role="status">
            Checking advisories for {selectedCity?.name}…
          </div>
        )}

        {!alertsLoading && alertsError && (
          <div className="error-banner dashboard-error" role="alert">
            <span>Could not load advisories: {alertsError}</span>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setAlertsRetryToken((t) => t + 1)}
            >
              Retry
            </button>
          </div>
        )}

        {!alertsLoading && !alertsError && alertsData && alertsData.alerts?.length === 0 && (
          <p className="empty-hint alerts-empty">
            No active advisories triggered for {selectedCity?.name} over the next{" "}
            {alertsData.days || 3} days.
          </p>
        )}

        {!alertsLoading && !alertsError && alertsData?.alerts?.length > 0 && (
          <div className="alerts-grid">
            {alertsData.alerts.map((alert, idx) => (
              <article
                key={`${alert.type}-${alert.date}-${idx}`}
                className={`alert-card alert-card--${alert.severity === "high" ? "high" : "moderate"}`}
              >
                <div className="alert-card__top">
                  <strong className="alert-card__type">
                    {ALERT_TYPE_LABELS[alert.type] || alert.type}
                  </strong>
                  <span className={`severity-badge severity-badge--${alert.severity}`}>
                    {alert.severity}
                  </span>
                </div>
                <div className="alert-card__meta">
                  <span>Date: {alert.date}</span>
                  <span>
                    Triggered:{" "}
                    <strong>
                      {formatNumber(alert.metric_value, alert.unit || "")}
                    </strong>{" "}
                    (threshold {formatNumber(alert.threshold, alert.unit || "")})
                  </span>
                </div>
                {alert.message && <p className="alert-card__msg">{alert.message}</p>}
                <p className="alert-card__disclaimer">
                  Automated advisory, not an official IMD warning
                </p>
              </article>
            ))}
          </div>
        )}
        </section>
      )}

      {selectedCity && data && !error && (
        <>
          <section className="dashboard-hero" aria-label="Current conditions">
            <div className="dashboard-hero__main">
              <div>
                <h2 className="dashboard-hero__city">
                  {selectedCity.name}
                  {selectedCity.isMyLocation && (
                    <span className="location-badge">My location</span>
                  )}
                </h2>
                <p className="dashboard-hero__desc">
                  {current.weather_description || "Current conditions"}
                  {selectedCity.isMyLocation && selectedCity.accuracy != null && (
                    <span className="gps-accuracy">
                      {" "}
                      · GPS accuracy: ±{Math.round(selectedCity.accuracy)} m
                    </span>
                  )}
                  {selectedCity.isMyLocation && selectedCity.reverseFailed && (
                    <span className="gps-accuracy">
                      {" "}
                      · Place name unavailable, showing coordinates
                    </span>
                  )}
                </p>
              </div>
              <div className="dashboard-hero__temp">
                {formatNumber(current.temperature_c, "°C")}
              </div>
            </div>

            <div className="metrics-grid">
              <div className="metric-card">
                <span className="metric-card__label">Feels like</span>
                <strong className="metric-card__value">
                  {formatNumber(current.feels_like_c, "°C")}
                </strong>
              </div>
              <div className="metric-card">
                <span className="metric-card__label">Humidity</span>
                <strong className="metric-card__value">
                  {formatNumber(current.humidity_pct, "%", 0)}
                </strong>
              </div>
              <div className="metric-card">
                <span className="metric-card__label">Wind</span>
                <strong className="metric-card__value">
                  {formatNumber(current.wind_speed_kmh, "km/h")}
                </strong>
              </div>
              <div className="metric-card">
                <span className="metric-card__label">Rain</span>
                <strong className="metric-card__value">
                  {formatNumber(current.rain_mm ?? current.precipitation_mm, "mm")}
                </strong>
              </div>
              <div className="metric-card">
                <span className="metric-card__label">UV Index</span>
                <strong className="metric-card__value">
                  {formatNumber(current.uv_index, "")}
                </strong>
              </div>
              <div className="metric-card">
                <span className="metric-card__label">US AQI</span>
                <strong className="metric-card__value">
                  {air ? `${formatNumber(air.us_aqi, "", 0)} (${air.aqi_category || "—"})` : "Unavailable"}
                </strong>
              </div>
              <div className="metric-card">
                <span className="metric-card__label">PM2.5</span>
                <strong className="metric-card__value">
                  {air ? formatNumber(air.pm2_5_ugm3, "µg/m³") : "Unavailable"}
                </strong>
              </div>
            </div>

            {todayForecast && (
              <div className="today-forecast-bar" aria-label="Today's forecast">
                <div className="today-forecast-bar__item">
                  <span className="metric-card__label">Today&apos;s Forecast</span>
                  <strong className="metric-card__value">
                    {todayForecast.weather_description || "—"}
                  </strong>
                </div>
                <div className="today-forecast-bar__item">
                  <span className="metric-card__label">Today Min / Max</span>
                  <strong className="metric-card__value">
                    {formatNumber(todayForecast.temp_min_c, "°")} /{" "}
                    {formatNumber(todayForecast.temp_max_c, "°C")}
                  </strong>
                </div>
                <div className="today-forecast-bar__item">
                  <span className="metric-card__label">Rain Chance</span>
                  <strong className="metric-card__value">
                    {formatNumber(todayForecast.rain_probability_max_pct, "%", 0)} (
                    {formatNumber(todayForecast.precipitation_sum_mm, "mm")})
                  </strong>
                </div>
                <div className="today-forecast-bar__item">
                  <span className="metric-card__label">Max Wind / UV</span>
                  <strong className="metric-card__value">
                    {formatNumber(todayForecast.wind_speed_max_kmh, "km/h")} · UV{" "}
                    {formatNumber(todayForecast.uv_index_max, "")}
                  </strong>
                </div>
              </div>
            )}
          </section>

          <DashboardCharts hourly={data?.hourly} daily={daily} currentTime={current.time} />

          <section className="dashboard-section" aria-labelledby="hourly-heading">
            <h3 id="hourly-heading" className="dashboard-section__title">
              Next 12 Hours
            </h3>
            {next12Hours.length === 0 ? (
              <p className="empty-hint">No hourly forecast available.</p>
            ) : (
              <div className="hourly-strip">
                {next12Hours.map((hour) => (
                  <div key={hour.time} className="hour-card">
                    <span className="hour-card__time">{formatHourLabel(hour.time)}</span>
                    <strong className="hour-card__temp">
                      {formatNumber(hour.temperature_c, "°C")}
                    </strong>
                    <span className="hour-card__desc">{hour.weather_description || "—"}</span>
                    <span className="hour-card__meta">
                      Rain {formatNumber(hour.rain_probability_pct, "%", 0)}
                    </span>
                    <span className="hour-card__meta">
                      Wind {formatNumber(hour.wind_speed_kmh, "km/h", 0)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="dashboard-section" aria-labelledby="daily-heading">
            <h3 id="daily-heading" className="dashboard-section__title">
              7-Day Forecast
            </h3>
            <div
              tabIndex={0}
              role="region"
              aria-labelledby="daily-heading"
              className="table-wrapper"
            >
              <table className="forecast-table">
                <caption className="sr-only">7-day weather forecast for {selectedCity?.name}</caption>
                <thead>
                  <tr>
                    <th scope="col">Day</th>
                    <th scope="col">Condition</th>
                    <th scope="col">Min / Max</th>
                    <th scope="col">Rain</th>
                    <th scope="col">Max Wind</th>
                    <th scope="col">Max UV</th>
                  </tr>
                </thead>
                <tbody>
                  {daily.map((day) => (
                    <tr key={day.date}>
                      <th scope="row">{formatDayLabel(day.date)}</th>
                      <td>{day.weather_description || "—"}</td>
                      <td>
                        {formatNumber(day.temp_min_c, "°")} / {formatNumber(day.temp_max_c, "°C")}
                      </td>
                      <td>
                        {formatNumber(day.rain_probability_max_pct, "%", 0)} ·{" "}
                        {formatNumber(day.precipitation_sum_mm, "mm")}
                      </td>
                      <td>{formatNumber(day.wind_speed_max_kmh, "km/h")}</td>
                      <td>{formatNumber(day.uv_index_max, "")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
