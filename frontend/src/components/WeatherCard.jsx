function getConditionTheme(code) {
  if (code === null || code === undefined) {
    return "default";
  }
  if (code === 0 || code === 1) {
    return "clear";
  }
  if (code === 2 || code === 3) {
    return "cloudy";
  }
  if (code === 45 || code === 48) {
    return "fog";
  }
  if (
    (code >= 51 && code <= 67) ||
    (code >= 80 && code <= 82)
  ) {
    return "rain";
  }
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) {
    return "snow";
  }
  if (code >= 95) {
    return "storm";
  }
  return "default";
}

function WeatherConditionIcon({ code, size = 32 }) {
  const theme = getConditionTheme(code);

  if (theme === "clear") {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <circle cx="12" cy="12" r="4" fill="#f59e0b" stroke="#d97706" />
        <line x1="12" y1="2" x2="12" y2="4" stroke="#d97706" />
        <line x1="12" y1="20" x2="12" y2="22" stroke="#d97706" />
        <line x1="4.93" y1="4.93" x2="6.34" y2="6.34" stroke="#d97706" />
        <line x1="17.66" y1="17.66" x2="19.07" y2="19.07" stroke="#d97706" />
        <line x1="2" y1="12" x2="4" y2="12" stroke="#d97706" />
        <line x1="20" y1="12" x2="22" y2="12" stroke="#d97706" />
        <line x1="4.93" y1="19.07" x2="6.34" y2="17.66" stroke="#d97706" />
        <line x1="17.66" y1="6.34" x2="19.07" y2="4.93" stroke="#d97706" />
      </svg>
    );
  }

  if (theme === "rain") {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z" fill="#e0f2fe" stroke="#0284c7" />
        <line x1="9" y1="19" x2="8" y2="22" stroke="#0284c7" />
        <line x1="13" y1="19" x2="12" y2="22" stroke="#0284c7" />
        <line x1="17" y1="19" x2="16" y2="22" stroke="#0284c7" />
      </svg>
    );
  }

  if (theme === "storm") {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z" fill="#e2e8f0" stroke="#475569" />
        <polyline points="13 11 10 16 14 16 11 21" stroke="#d97706" />
      </svg>
    );
  }

  if (theme === "snow") {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z" fill="#f1f5f9" stroke="#64748b" />
        <circle cx="9" cy="20" r="1" fill="#0284c7" stroke="none" />
        <circle cx="13" cy="21" r="1" fill="#0284c7" stroke="none" />
        <circle cx="17" cy="20" r="1" fill="#0284c7" stroke="none" />
      </svg>
    );
  }

  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z" fill="#e2e8f0" stroke="#64748b" />
    </svg>
  );
}

function formatDayShort(dateStr) {
  if (!dateStr) {
    return "";
  }
  const parsed = new Date(`${dateStr}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) {
    return dateStr;
  }
  return parsed.toLocaleDateString("en-IN", { weekday: "short" });
}

function formatTemp(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) {
    return null;
  }
  return `${Math.round(Number(val))}°C`;
}

export default function WeatherCard({ weatherData }) {
  if (!weatherData) {
    return null;
  }

  const { location, current, forecast, alerts, advisory_disclaimer: disclaimer, air_quality: aqi } =
    weatherData;

  const primaryCode = current?.weather_code ?? forecast?.[0]?.weather_code;
  const conditionTheme = getConditionTheme(primaryCode);

  const locationLabel = location
    ? [location.name, location.state, location.country].filter(Boolean).join(", ")
    : null;

  const mainTemp = formatTemp(current?.temperature_c);
  const conditionText = current?.weather_description || forecast?.[0]?.weather_description;
  const feelsLike = formatTemp(current?.feels_like_c);
  const humidity =
    current?.humidity_pct !== null && current?.humidity_pct !== undefined
      ? `${Math.round(Number(current.humidity_pct))}%`
      : null;
  const wind =
    current?.wind_speed_kmh !== null && current?.wind_speed_kmh !== undefined
      ? `${Math.round(Number(current.wind_speed_kmh))} km/h`
      : null;
  const rainChance =
    forecast?.[0]?.rain_probability_max_pct !== null &&
    forecast?.[0]?.rain_probability_max_pct !== undefined
      ? `${Math.round(Number(forecast[0].rain_probability_max_pct))}%`
      : null;

  const metrics = [
    feelsLike && { label: "Feels like", value: feelsLike },
    humidity && { label: "Humidity", value: humidity },
    wind && { label: "Wind", value: wind },
    rainChance && { label: "Rain chance", value: rainChance },
    aqi?.us_aqi !== undefined &&
      aqi?.us_aqi !== null && {
        label: "US AQI",
        value: `${aqi.us_aqi}${aqi.aqi_category ? ` (${aqi.aqi_category})` : ""}`,
      },
  ].filter(Boolean);

  return (
    <div className={`weather-card weather-card--${conditionTheme}`}>
      {Array.isArray(alerts) && alerts.length > 0 && (
        <div className="weather-card__alerts" role="alert">
          <div className="weather-card__alerts-header">
            <span className="weather-card__alert-badge">Weather Advisory</span>
            {disclaimer && <span className="weather-card__alert-disclaimer">{disclaimer}</span>}
          </div>
          <ul className="weather-card__alerts-list">
            {alerts.map((alert, idx) => (
              <li
                key={`${alert.type || "alert"}-${alert.date || idx}`}
                className={`weather-card__alert-item weather-card__alert-item--${alert.severity || "moderate"}`}
              >
                {alert.message}
              </li>
            ))}
          </ul>
        </div>
      )}

      {(locationLabel || mainTemp || conditionText) && (
        <div className="weather-card__header">
          <div className="weather-card__title-group">
            {locationLabel && <div className="weather-card__location">{locationLabel}</div>}
            {conditionText && <div className="weather-card__condition">{conditionText}</div>}
          </div>
          <div className="weather-card__temp-group">
            {primaryCode !== undefined && primaryCode !== null && (
              <WeatherConditionIcon code={primaryCode} size={34} />
            )}
            {mainTemp && <div className="weather-card__temp">{mainTemp}</div>}
          </div>
        </div>
      )}

      {metrics.length > 0 && (
        <div className="weather-card__metrics">
          {metrics.map((m) => (
            <div key={m.label} className="weather-card__metric">
              <span className="weather-card__metric-label">{m.label}</span>
              <span className="weather-card__metric-value">{m.value}</span>
            </div>
          ))}
        </div>
      )}

      {Array.isArray(forecast) && forecast.length > 0 && (
        <div className="weather-card__forecast" aria-label="Short forecast">
          {forecast.map((day, idx) => {
            const maxT = formatTemp(day.temp_max_c);
            const minT = formatTemp(day.temp_min_c);
            const rain =
              day.rain_probability_max_pct !== null &&
              day.rain_probability_max_pct !== undefined
                ? `${Math.round(Number(day.rain_probability_max_pct))}%`
                : null;
            return (
              <div key={day.date || idx} className="weather-card__forecast-day">
                <span className="weather-card__forecast-label">{formatDayShort(day.date)}</span>
                {day.weather_code !== undefined && day.weather_code !== null && (
                  <WeatherConditionIcon code={day.weather_code} size={20} />
                )}
                {(maxT || minT) && (
                  <span className="weather-card__forecast-temps">
                    {maxT ?? "—"}
                    {minT ? ` / ${minT}` : ""}
                  </span>
                )}
                {rain && <span className="weather-card__forecast-rain">{rain} rain</span>}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
