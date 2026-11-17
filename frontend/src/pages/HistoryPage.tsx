import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { pastPredictions, type HistoryFilters, type PastPrediction } from "../lib/api";
import { FEATURE_COLUMNS, toReadable } from "../lib/features";
import { downloadCsv, formatDateTime, formatHour, formatNumber, formatRentals, isoDate, parseApiDate } from "../lib/format";
import { useChartColors } from "../lib/theme";
import { DataTable, type Column } from "../components/DataTable";
import { Card, Empty, ErrorBox, Kpi, Segmented, Spinner } from "../components/ui";

type Range = "1d" | "7d" | "30d" | "all" | "custom";

const RANGE_DAYS: Record<Exclude<Range, "all" | "custom">, number> = { "1d": 0, "7d": 6, "30d": 29 };

function rangeDates(range: Range): { start?: string; end?: string } {
  if (range === "all" || range === "custom") return {};
  const end = new Date();
  const start = new Date();
  start.setDate(end.getDate() - RANGE_DAYS[range]);
  return { start: isoDate(start), end: isoDate(end) };
}

const COLUMNS: Column<PastPrediction>[] = [
  { key: "created_at", header: "Made at", render: (r) => formatDateTime(r.created_at), sortValue: (r) => r.created_at },
  {
    key: "source",
    header: "Source",
    render: (r) => <span className={`badge badge-${r.source}`}>{r.source}</span>,
    sortValue: (r) => r.source,
  },
  { key: "model", header: "Model", render: (r) => (r.model_version ? `v${r.model_version}` : "–"), sortValue: (r) => Number(r.model_version ?? 0) },
  {
    key: "when",
    header: "When",
    render: (r) => {
      const f = toReadable(r.features);
      return `${f.weekday.slice(0, 3)} ${formatHour(f.hour)} · ${f.month.slice(0, 3)} ${f.year}`;
    },
    sortValue: (r) => (r.features.mnth ?? 0) * 100 + (r.features.hr ?? 0),
  },
  { key: "day", header: "Day type", render: (r) => (r.features.holiday ? "Holiday" : r.features.workingday ? "Working" : "Weekend") },
  {
    key: "weather",
    header: "Weather",
    render: (r) => {
      const f = toReadable(r.features);
      return `${f.weatherIcon} ${f.weather}`;
    },
    sortValue: (r) => r.features.weathersit ?? 0,
  },
  { key: "temp", header: "Temp", render: (r) => `${formatNumber(toReadable(r.features).temperature)} °C`, sortValue: (r) => r.features.temp ?? 0, align: "right" },
  { key: "hum", header: "Humidity", render: (r) => `${Math.round(toReadable(r.features).humidity)} %`, sortValue: (r) => r.features.hum ?? 0, align: "right" },
  { key: "wind", header: "Wind", render: (r) => `${formatNumber(toReadable(r.features).wind)} km/h`, sortValue: (r) => r.features.windspeed ?? 0, align: "right" },
  {
    key: "prediction",
    header: "Predicted",
    render: (r) => <strong>{formatRentals(r.prediction)}</strong>,
    sortValue: (r) => r.prediction,
    align: "right",
  },
];

export default function HistoryPage() {
  const [range, setRange] = useState<Range>("7d");
  const [custom, setCustom] = useState(() => rangeDates("7d"));
  const [source, setSource] = useState<HistoryFilters["source"]>("all");
  const [modelVersion, setModelVersion] = useState("");
  const [limit, setLimit] = useState(500);
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [rows, setRows] = useState<PastPrediction[]>([]);
  const [versions, setVersions] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [loadedAt, setLoadedAt] = useState<Date | null>(null);
  const colors = useChartColors();

  const dates = range === "custom" ? custom : rangeDates(range);
  const invalidRange = Boolean(dates.start && dates.end && dates.start > dates.end);

  const load = useCallback(async () => {
    if (invalidRange) return;
    setLoading(true);
    setError(null);
    try {
      const result = await pastPredictions({
        source,
        startDate: dates.start,
        endDate: dates.end,
        modelVersion: modelVersion || undefined,
        limit,
      });
      setRows(result);
      setLoadedAt(new Date());
      setVersions((previous) =>
        Array.from(new Set([...previous, ...result.map((r) => r.model_version).filter((v): v is string => Boolean(v))])).sort(
          (a, b) => Number(b) - Number(a),
        ),
      );
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [source, dates.start, dates.end, modelVersion, limit, invalidRange]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!autoRefresh) return;
    const timer = window.setInterval(() => void load(), 30000);
    return () => window.clearInterval(timer);
  }, [autoRefresh, load]);

  const stats = useMemo(() => {
    const values = rows.map((r) => Math.max(0, r.prediction));
    const webapp = rows.filter((r) => r.source === "webapp").length;
    const timeline = (kind: string) =>
      rows
        .filter((r) => r.source === kind)
        .map((r) => ({ t: parseApiDate(r.created_at).getTime(), rentals: Math.max(0, r.prediction), source: kind }));
    const byHour = Array.from({ length: 24 }, (_, hour) => {
      const inHour = rows.filter((r) => r.features.hr === hour).map((r) => Math.max(0, r.prediction));
      return { hour, rentals: inHour.length ? inHour.reduce((a, b) => a + b, 0) / inHour.length : 0, count: inHour.length };
    });
    return {
      mean: values.length ? values.reduce((a, b) => a + b, 0) / values.length : 0,
      max: values.length ? Math.max(...values) : 0,
      webapp,
      scheduled: rows.length - webapp,
      models: new Set(rows.map((r) => r.model_version)).size,
      webappSeries: timeline("webapp"),
      scheduledSeries: timeline("scheduled"),
      byHour,
    };
  }, [rows]);

  const tooltipStyle = { background: colors["--surface"], border: `1px solid ${colors["--border"]}`, borderRadius: 8, color: colors["--text"] };
  const axisTick = { fill: colors["--text-muted"], fontSize: 11 };
  const spanDays = (() => {
    const times = rows.map((r) => parseApiDate(r.created_at).getTime());
    return times.length ? (Math.max(...times) - Math.min(...times)) / 86400000 : 0;
  })();
  const formatTick = (t: number) =>
    new Date(t).toLocaleString(undefined, spanDays > 2 ? { month: "short", day: "numeric" } : { hour: "2-digit", minute: "2-digit" });

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Past predictions</h1>
          <p className="muted">
            Everything the model has predicted, from this web app (<code>webapp</code>) and from the Airflow prediction job (
            <code>scheduled</code>).
          </p>
        </div>
        <div className="head-actions">
          <label className="toggle">
            <input type="checkbox" checked={autoRefresh} onChange={(event) => setAutoRefresh(event.target.checked)} />
            Auto-refresh
          </label>
          <button type="button" className="btn btn-ghost" onClick={() => void load()} disabled={loading}>
            {loading ? <Spinner /> : "↻"} Refresh
          </button>
        </div>
      </div>

      <Card className="filters">
        <div className="filter-row">
          <div className="field">
            <span className="field-label">Period</span>
            <Segmented<Range>
              label="Period"
              value={range}
              onChange={(next) => {
                if (next === "custom") setCustom(rangeDates(range === "custom" ? "7d" : range));
                setRange(next);
              }}
              options={[
                { value: "1d", label: "Today" },
                { value: "7d", label: "7 days" },
                { value: "30d", label: "30 days" },
                { value: "all", label: "All" },
                { value: "custom", label: "Custom" },
              ]}
            />
          </div>
          {range === "custom" && (
            <>
              <label className="field">
                <span className="field-label">Start date</span>
                <input type="date" value={custom.start ?? ""} onChange={(event) => setCustom((c) => ({ ...c, start: event.target.value || undefined }))} />
              </label>
              <label className="field">
                <span className="field-label">End date</span>
                <input type="date" value={custom.end ?? ""} onChange={(event) => setCustom((c) => ({ ...c, end: event.target.value || undefined }))} />
              </label>
            </>
          )}
          <div className="field">
            <span className="field-label">Prediction source</span>
            <Segmented<HistoryFilters["source"]>
              label="Prediction source"
              value={source}
              onChange={setSource}
              options={[
                { value: "all", label: "all" },
                { value: "webapp", label: "webapp", title: "Made in this web app" },
                { value: "scheduled", label: "scheduled", title: "Made by the Airflow prediction job" },
              ]}
            />
          </div>
          <label className="field">
            <span className="field-label">Model version</span>
            <select value={modelVersion} onChange={(event) => setModelVersion(event.target.value)}>
              <option value="">All versions</option>
              {versions.map((version) => (
                <option key={version} value={version}>
                  v{version}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field-label">Show up to</span>
            <select value={limit} onChange={(event) => setLimit(Number(event.target.value))}>
              {[100, 500, 1000].map((value) => (
                <option key={value} value={value}>
                  {value} latest
                </option>
              ))}
            </select>
          </label>
        </div>
        {invalidRange && <div className="alert alert-error">The start date must not be after the end date.</div>}
      </Card>

      {error !== null ? (
        <ErrorBox error={error} onRetry={() => void load()} />
      ) : rows.length === 0 && !loading ? (
        <Empty icon="🗂️" title="No predictions for these filters">
          Try a longer period or another source. Scheduled predictions appear when the Airflow prediction DAG scores new files.
        </Empty>
      ) : (
        <>
          {rows.length >= limit && (
            <div className="alert alert-warn">
              Showing the latest {limit} predictions only. Narrow the period or raise the limit to see older ones.
            </div>
          )}
          <div className="kpis">
            <Kpi label="Predictions" value={rows.length.toLocaleString()} sub={loadedAt ? `updated ${loadedAt.toLocaleTimeString()}` : undefined} />
            <Kpi label="Average demand" value={formatRentals(stats.mean)} sub={`max ${formatRentals(stats.max)}`} />
            <Kpi label="webapp" value={stats.webapp.toLocaleString()} sub="made in this app" />
            <Kpi label="scheduled" value={stats.scheduled.toLocaleString()} sub="made by Airflow" />
            <Kpi label="Model versions" value={stats.models} />
          </div>

          <div className="chart-grid">
            <Card title="Predictions over time">
              <div className="chart-md">
                <ResponsiveContainer width="100%" height="100%">
                  <ScatterChart margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                    <CartesianGrid vertical={false} stroke={colors["--grid"]} />
                    <XAxis
                      dataKey="t"
                      type="number"
                      domain={["dataMin", "dataMax"]}
                      tickCount={6}
                      minTickGap={40}
                      tickFormatter={formatTick}
                      tick={axisTick}
                      tickLine={false}
                      axisLine={false}
                    />
                    <YAxis dataKey="rentals" type="number" tick={axisTick} tickLine={false} axisLine={false} />
                    <Tooltip
                      contentStyle={tooltipStyle}
                      formatter={(value, name) => (name === "t" ? [new Date(Number(value)).toLocaleString(), "time"] : [formatRentals(Number(value)), "rentals"])}
                    />
                    <Legend wrapperStyle={{ fontSize: 12, color: colors["--text-muted"] }} />
                    {source !== "scheduled" && <Scatter name="webapp" data={stats.webappSeries} fill={colors["--accent"]} />}
                    {source !== "webapp" && <Scatter name="scheduled" data={stats.scheduledSeries} fill={colors["--series-scheduled"]} />}
                  </ScatterChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Average predicted demand by hour of day">
              <div className="chart-md">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={stats.byHour} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                    <CartesianGrid vertical={false} stroke={colors["--grid"]} />
                    <XAxis dataKey="hour" tick={axisTick} tickLine={false} axisLine={false} interval={2} />
                    <YAxis tick={axisTick} tickLine={false} axisLine={false} />
                    <Tooltip
                      cursor={{ fill: colors["--grid"] }}
                      contentStyle={tooltipStyle}
                      labelFormatter={(hour) => formatHour(Number(hour))}
                      formatter={(value, _name, item) => [
                        `${formatRentals(Number(value))} (${(item.payload as { count: number }).count} predictions)`,
                        "avg rentals",
                      ]}
                    />
                    <Bar dataKey="rentals" fill={colors["--accent-2"]} radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>

          <Card
            title="Predictions and the features used"
            actions={
              <button
                type="button"
                className="btn btn-ghost"
                disabled={!rows.length}
                onClick={() =>
                  downloadCsv(
                    `past_predictions_${isoDate(new Date())}.csv`,
                    rows.map((r) => ({
                      created_at: r.created_at,
                      source: r.source,
                      model_name: r.model_name,
                      model_version: r.model_version ?? "",
                      ...Object.fromEntries(FEATURE_COLUMNS.map((name) => [name, r.features[name] ?? ""])),
                      prediction: r.prediction,
                    })),
                  )
                }
              >
                ⤓ Download CSV
              </button>
            }
          >
            <DataTable rows={rows} columns={COLUMNS} rowKey={(row) => row.id} initialSort={{ key: "created_at", desc: true }} />
          </Card>
        </>
      )}
    </div>
  );
}
