import { useMemo, useRef, useState } from "react";
import Papa from "papaparse";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { predict } from "../lib/api";
import { FEATURE_COLUMNS, csvTemplate, parseBatchRecords, toReadable, type ModelFeatures, type ParsedBatch } from "../lib/features";
import { downloadCsv, downloadText, formatHour, formatNumber, formatRentals } from "../lib/format";
import { useChartColors } from "../lib/theme";
import { DataTable, type Column } from "../components/DataTable";
import { Card, Empty, ErrorBox, Kpi, Spinner } from "../components/ui";

const CHUNK = 500;

interface Loaded extends ParsedBatch {
  fileName: string;
}

interface Row {
  index: number;
  features: ModelFeatures;
  prediction?: number;
  actual: number | null;
}

interface BatchResult {
  predictions: number[];
  model: string;
}

function readableColumns(withPrediction: boolean, withActual: boolean): Column<Row>[] {
  const columns: Column<Row>[] = [
    { key: "index", header: "#", render: (r) => r.index + 1, sortValue: (r) => r.index, align: "right" },
    { key: "when", header: "When", render: (r) => { const f = toReadable(r.features); return `${f.weekday.slice(0, 3)} ${formatHour(f.hour)}`; }, sortValue: (r) => r.features.weekday * 24 + r.features.hr },
    { key: "month", header: "Month", render: (r) => toReadable(r.features).month.slice(0, 3), sortValue: (r) => r.features.mnth },
    { key: "year", header: "Year", render: (r) => 2011 + r.features.yr },
    { key: "day", header: "Day type", render: (r) => (r.features.holiday ? "Holiday" : r.features.workingday ? "Working" : "Weekend") },
    { key: "weather", header: "Weather", render: (r) => { const f = toReadable(r.features); return `${f.weatherIcon} ${f.weather}`; }, sortValue: (r) => r.features.weathersit },
    { key: "temp", header: "Temp", render: (r) => `${formatNumber(r.features.temp * 41)} °C`, sortValue: (r) => r.features.temp, align: "right" },
    { key: "hum", header: "Humidity", render: (r) => `${Math.round(r.features.hum * 100)} %`, sortValue: (r) => r.features.hum, align: "right" },
    { key: "wind", header: "Wind", render: (r) => `${formatNumber(r.features.windspeed * 67)} km/h`, sortValue: (r) => r.features.windspeed, align: "right" },
  ];
  if (withPrediction) {
    columns.push({
      key: "prediction",
      header: "Predicted",
      render: (r) => <strong>{formatRentals(r.prediction ?? 0)}</strong>,
      sortValue: (r) => r.prediction ?? 0,
      align: "right",
    });
  }
  if (withPrediction && withActual) {
    columns.push(
      { key: "actual", header: "Actual", render: (r) => (r.actual === null ? "–" : r.actual), sortValue: (r) => r.actual ?? -1, align: "right" },
      {
        key: "error",
        header: "Error",
        render: (r) => (r.actual === null ? "–" : <span className="muted">{formatRentals(Math.abs((r.prediction ?? 0) - r.actual))}</span>),
        sortValue: (r) => (r.actual === null ? -1 : Math.abs((r.prediction ?? 0) - r.actual)),
        align: "right",
      },
    );
  }
  return columns;
}

export default function BatchPrediction({ onPredicted }: { onPredicted: () => void }) {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [result, setResult] = useState<BatchResult | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const colors = useChartColors();

  function load(file: File) {
    setResult(null);
    setError(null);
    setParseError(null);
    Papa.parse<Record<string, string>>(file, {
      header: true,
      skipEmptyLines: "greedy",
      complete: (parsed) => {
        const header = parsed.meta.fields ?? [];
        if (!header.length || !parsed.data.length) {
          setLoaded(null);
          setParseError("The file is empty or has no header row.");
          return;
        }
        setLoaded({ fileName: file.name, ...parseBatchRecords(parsed.data, header) });
      },
      error: (problem) => {
        setLoaded(null);
        setParseError(`Could not read the CSV: ${problem.message}`);
      },
    });
  }

  async function run() {
    if (!loaded) return;
    setError(null);
    setResult(null);
    setProgress(0);
    try {
      const predictions: number[] = [];
      let model = "";
      for (let start = 0; start < loaded.rows.length; start += CHUNK) {
        const response = await predict(loaded.rows.slice(start, start + CHUNK), 60000);
        predictions.push(...response.predictions.map((item) => item.prediction));
        model = `${response.model_name} v${response.model_version}`;
        setProgress(Math.min(1, (start + CHUNK) / loaded.rows.length));
      }
      setResult({ predictions, model });
      onPredicted();
    } catch (caught) {
      setError(caught);
    } finally {
      setProgress(null);
    }
  }

  const rows: Row[] = useMemo(
    () =>
      (loaded?.rows ?? []).map((features, index) => ({
        index,
        features,
        prediction: result?.predictions[index],
        actual: loaded?.actuals[index] ?? null,
      })),
    [loaded, result],
  );

  const hasActual = rows.some((row) => row.actual !== null);
  const blocking = !loaded || loaded.missingColumns.length > 0 || loaded.issues.length > 0;

  const summary = useMemo(() => {
    if (!result) return null;
    const values = result.predictions.map((value) => Math.max(0, value));
    const total = values.reduce((sum, value) => sum + value, 0);
    const peakIndex = values.indexOf(Math.max(...values));
    const byHour = Array.from({ length: 24 }, (_, hour) => {
      const inHour = rows.filter((row) => row.features.hr === hour).map((row) => Math.max(0, row.prediction ?? 0));
      return { hour, rentals: inHour.length ? inHour.reduce((a, b) => a + b, 0) / inHour.length : 0, count: inHour.length };
    });
    const labelled = rows.filter((row) => row.actual !== null);
    const mae = labelled.length
      ? labelled.reduce((sum, row) => sum + Math.abs((row.prediction ?? 0) - (row.actual ?? 0)), 0) / labelled.length
      : null;
    return { total, mean: total / values.length, peak: rows[peakIndex], byHour, mae };
  }, [result, rows]);

  function exportResults() {
    downloadCsv(
      `predictions_${loaded?.fileName ?? "batch"}`,
      rows.map((row) => ({
        ...Object.fromEntries(FEATURE_COLUMNS.map((name) => [name, row.features[name]])),
        ...(hasActual ? { cnt: row.actual ?? "" } : {}),
        prediction: Math.round((row.prediction ?? 0) * 100) / 100,
      })),
    );
  }

  return (
    <div className="stack">
      <Card
        title="Upload inference data"
        actions={
          <button type="button" className="btn btn-ghost" onClick={() => downloadText("bike_demand_template.csv", csvTemplate())}>
            ⤓ Template CSV
          </button>
        }
      >
        <div
          className={`dropzone ${dragging ? "dragging" : ""}`}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            const file = event.dataTransfer.files[0];
            if (file) load(file);
          }}
          onClick={() => input.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(event) => (event.key === "Enter" || event.key === " ") && input.current?.click()}
        >
          <input
            ref={input}
            type="file"
            accept=".csv,text/csv"
            hidden
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) load(file);
              event.target.value = "";
            }}
          />
          <span className="dropzone-icon" aria-hidden>
            📄
          </span>
          {loaded ? (
            <>
              <strong>{loaded.fileName}</strong>
              <span className="muted">
                {loaded.rows.length} rows · click or drop another file to replace it
              </span>
            </>
          ) : (
            <>
              <strong>Drop a CSV here, or click to choose one</strong>
              <span className="muted">
                Needs the 12 feature columns ({FEATURE_COLUMNS.join(", ")}). Other columns such as <code>instant</code>,{" "}
                <code>dteday</code> or <code>cnt</code> are ignored.
              </span>
            </>
          )}
        </div>

        {parseError && <div className="alert alert-error">{parseError}</div>}

        {loaded && (
          <div className="checks">
            {loaded.missingColumns.length > 0 ? (
              <div className="alert alert-error">
                <div>
                  <strong>Missing columns</strong>
                  <p>{loaded.missingColumns.join(", ")}</p>
                </div>
              </div>
            ) : loaded.issues.length > 0 ? (
              <div className="alert alert-error">
                <div>
                  <strong>
                    {loaded.issues.length} invalid value{loaded.issues.length > 1 ? "s" : ""} – fix the file before predicting
                  </strong>
                  <ul className="issues">
                    {loaded.issues.slice(0, 8).map((issue) => (
                      <li key={`${issue.row}-${issue.column}`}>
                        Row {issue.row} · <code>{issue.column}</code> {issue.message}
                      </li>
                    ))}
                    {loaded.issues.length > 8 && <li>…and {loaded.issues.length - 8} more</li>}
                  </ul>
                </div>
              </div>
            ) : (
              <div className="alert alert-ok">
                <span>
                  ✓ All {loaded.rows.length} rows are valid.
                  {loaded.ignoredColumns.length > 0 && <span className="muted"> Ignored columns: {loaded.ignoredColumns.join(", ")}.</span>}
                  {hasActual && <span className="muted"> The file has a <code>cnt</code> column, so predictions will be compared with it.</span>}
                </span>
              </div>
            )}

            <div className="form-actions">
              <button type="button" className="btn btn-primary btn-lg" disabled={blocking || progress !== null} onClick={() => void run()}>
                {progress !== null && <Spinner />}
                {progress !== null ? `Predicting… ${Math.round(progress * 100)}%` : `Predict ${loaded.rows.length} rows`}
              </button>
            </div>
            {progress !== null && (
              <div className="progress" aria-hidden>
                <div style={{ width: `${Math.max(4, progress * 100)}%` }} />
              </div>
            )}
            {error !== null && <ErrorBox error={error} onRetry={() => void run()} />}
          </div>
        )}
      </Card>

      {result && summary && (
        <>
          <div className="kpis">
            <Kpi label="Rows predicted" value={rows.length} sub={result.model} />
            <Kpi label="Total rentals" value={formatRentals(summary.total)} sub="sum of all rows" />
            <Kpi label="Average per hour" value={formatRentals(summary.mean)} />
            <Kpi
              label="Busiest row"
              value={formatRentals(summary.peak.prediction ?? 0)}
              sub={`#${summary.peak.index + 1} · ${toReadable(summary.peak.features).weekday.slice(0, 3)} ${formatHour(summary.peak.features.hr)}`}
            />
            {summary.mae !== null && <Kpi label="Mean abs. error" value={formatRentals(summary.mae)} sub="vs cnt in the file" tone="accent" />}
          </div>

          <Card title="Average predicted demand by hour">
            <div className="chart-md">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={summary.byHour.filter((item) => item.count > 0)} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                  <CartesianGrid vertical={false} stroke={colors["--grid"]} />
                  <XAxis dataKey="hour" tickFormatter={(hour) => formatHour(Number(hour))} tick={{ fill: colors["--text-muted"], fontSize: 11 }} tickLine={false} axisLine={false} />
                  <YAxis tick={{ fill: colors["--text-muted"], fontSize: 11 }} tickLine={false} axisLine={false} />
                  <Tooltip
                    cursor={{ fill: colors["--grid"] }}
                    contentStyle={{ background: colors["--surface"], border: `1px solid ${colors["--border"]}`, borderRadius: 8, color: colors["--text"] }}
                    labelFormatter={(hour) => formatHour(Number(hour))}
                    formatter={(value, _name, item) => [
                      `${formatRentals(Number(value))} (${(item.payload as { count: number }).count} rows)`,
                      "avg rentals",
                    ]}
                  />
                  <Bar dataKey="rentals" fill={colors["--accent"]} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>
        </>
      )}

      {loaded && loaded.rows.length > 0 && (
        <Card
          title={result ? "Predictions with their features" : "Preview"}
          actions={
            result && (
              <button type="button" className="btn btn-ghost" onClick={exportResults}>
                ⤓ Download CSV
              </button>
            )
          }
        >
          <DataTable rows={rows} columns={readableColumns(Boolean(result), hasActual)} rowKey={(row) => row.index} pageSize={result ? 15 : 8} />
        </Card>
      )}

      {!loaded && !parseError && (
        <Empty icon="📊" title="No file yet">
          Predictions for every row will show here with a summary, a chart by hour and a CSV export.
        </Empty>
      )}
    </div>
  );
}
