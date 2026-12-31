import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

function toNumericOrNull(value) {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

function formatHourShort(isoString) {
  if (!isoString || !isoString.includes("T")) {
    return isoString || "";
  }
  return isoString.split("T")[1].slice(0, 5);
}

function formatDayShort(dateStr) {
  if (!dateStr) {
    return "";
  }
  const parsed = new Date(`${dateStr}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) {
    return dateStr;
  }
  return parsed.toLocaleDateString("en-IN", { weekday: "short", day: "numeric" });
}

function getNext24Hours(hourly, currentTime) {
  if (!Array.isArray(hourly) || hourly.length === 0) {
    return [];
  }
  if (!currentTime) {
    return hourly.slice(0, 24);
  }
  const prefix = currentTime.slice(0, 13);
  const idx = hourly.findIndex((item) => (item.time || "").slice(0, 13) >= prefix);
  if (idx === -1) {
    return hourly.slice(0, 24);
  }
  return hourly.slice(idx, idx + 24);
}

function ChartTooltip({ active, payload, label }) {
  if (!active || !payload || payload.length === 0) {
    return null;
  }
  return (
    <div className="chart-tooltip">
      <div className="chart-tooltip__label">{label}</div>
      {payload.map((entry) => (
        <div key={entry.dataKey} className="chart-tooltip__row">
          <span style={{ color: entry.color }}>{entry.name}:</span>
          <strong>
            {entry.value === null || entry.value === undefined
              ? "N/A"
              : `${entry.value}${entry.unit || ""}`}
          </strong>
        </div>
      ))}
    </div>
  );
}

export default function DashboardCharts({ hourly, daily, currentTime }) {
  const hourlyData = getNext24Hours(hourly, currentTime).map((item) => ({
    label: formatHourShort(item.time),
    temp: toNumericOrNull(item.temperature_c),
    rainProb: toNumericOrNull(item.rain_probability_pct),
  }));

  const dailyData = (daily || []).slice(0, 7).map((item) => ({
    label: formatDayShort(item.date),
    tempMax: toNumericOrNull(item.temp_max_c),
    tempMin: toNumericOrNull(item.temp_min_c),
    rainMm: toNumericOrNull(item.precipitation_sum_mm),
  }));

  return (
    <div className="charts-grid">
      <section className="dashboard-section" aria-labelledby="chart-24h-heading">
        <h3 id="chart-24h-heading" className="dashboard-section__title">
          Next 24 Hours (°C &amp; Rain %)
        </h3>
        {hourlyData.length === 0 ? (
          <p className="empty-hint">No 24-hour data available.</p>
        ) : (
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={240}>
              <ComposedChart data={hourlyData} margin={{ top: 8, right: 4, left: -14, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis
                  dataKey="label"
                  tick={{ fontSize: 11 }}
                  minTickGap={24}
                  interval="preserveStartEnd"
                />
                <YAxis
                  yAxisId="temp"
                  tick={{ fontSize: 11 }}
                  unit="°"
                  width={42}
                  domain={["auto", "auto"]}
                />
                <YAxis
                  yAxisId="rain"
                  orientation="right"
                  tick={{ fontSize: 11 }}
                  unit="%"
                  width={40}
                  domain={[0, 100]}
                />
                <Tooltip content={<ChartTooltip />} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar
                  yAxisId="rain"
                  dataKey="rainProb"
                  name="Rain Prob"
                  unit="%"
                  fill="#93c5fd"
                  radius={[3, 3, 0, 0]}
                  barSize={10}
                />
                <Line
                  yAxisId="temp"
                  type="monotone"
                  dataKey="temp"
                  name="Temp"
                  unit="°C"
                  stroke="#0f62fe"
                  strokeWidth={2.5}
                  dot={false}
                  connectNulls={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>

      <section className="dashboard-section" aria-labelledby="chart-7d-heading">
        <h3 id="chart-7d-heading" className="dashboard-section__title">
          Next 7 Days (High/Low °C &amp; Rainfall mm)
        </h3>
        {dailyData.length === 0 ? (
          <p className="empty-hint">No 7-day data available.</p>
        ) : (
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={240}>
              <ComposedChart data={dailyData} margin={{ top: 8, right: 4, left: -14, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="label" tick={{ fontSize: 11 }} minTickGap={16} />
                <YAxis
                  yAxisId="temp"
                  tick={{ fontSize: 11 }}
                  unit="°"
                  width={42}
                  domain={["auto", "auto"]}
                />
                <YAxis
                  yAxisId="rain"
                  orientation="right"
                  tick={{ fontSize: 11 }}
                  unit="mm"
                  width={44}
                />
                <Tooltip content={<ChartTooltip />} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar
                  yAxisId="rain"
                  dataKey="rainMm"
                  name="Rainfall"
                  unit=" mm"
                  fill="#60a5fa"
                  radius={[3, 3, 0, 0]}
                  barSize={16}
                />
                <Line
                  yAxisId="temp"
                  type="monotone"
                  dataKey="tempMax"
                  name="High"
                  unit="°C"
                  stroke="#dc2626"
                  strokeWidth={2.2}
                  dot={{ r: 3 }}
                  connectNulls={false}
                />
                <Line
                  yAxisId="temp"
                  type="monotone"
                  dataKey="tempMin"
                  name="Low"
                  unit="°C"
                  stroke="#0284c7"
                  strokeWidth={2.2}
                  dot={{ r: 3 }}
                  connectNulls={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>
    </div>
  );
}
