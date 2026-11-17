import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { predict, type PredictionResponse } from "../lib/api";
import {
  DEFAULT_CONDITIONS,
  LIMITS,
  MONTHS,
  PRESETS,
  SEASONS,
  WEATHER,
  WEEKDAYS,
  YEARS,
  demandLevel,
  isWorkingDay,
  seasonOfMonth,
  toModelFeatures,
  type Conditions,
  type ModelFeatures,
} from "../lib/features";
import { formatHour, formatRentals } from "../lib/format";
import { useChartColors } from "../lib/theme";
import { Card, ErrorBox, Segmented, SliderField, Spinner } from "../components/ui";

interface Result {
  rentals: number;
  model: string;
  conditions: Conditions;
  features: ModelFeatures;
  at: Date;
}

interface Profile {
  hours: { hour: number; rentals: number }[];
  forHour: number;
}

export default function SinglePrediction({ onPredicted }: { onPredicted: () => void }) {
  const [conditions, setConditions] = useState<Conditions>(DEFAULT_CONDITIONS);
  const [result, setResult] = useState<Result | null>(null);
  const [history, setHistory] = useState<Result[]>([]);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [busy, setBusy] = useState<"predict" | "profile" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const colors = useChartColors();

  const set = <K extends keyof Conditions>(key: K, value: Conditions[K]) =>
    setConditions((previous) => ({ ...previous, [key]: value }));

  const features = toModelFeatures(conditions);
  const workingDay = isWorkingDay(conditions.weekday, conditions.holiday);

  const describe = (response: PredictionResponse) => `${response.model_name} v${response.model_version}`;

  async function runPrediction() {
    setBusy("predict");
    setError(null);
    try {
      const response = await predict([features]);
      const next: Result = {
        rentals: response.predictions[0].prediction,
        model: describe(response),
        conditions,
        features,
        at: new Date(),
      };
      setResult(next);
      setHistory((previous) => [next, ...previous].slice(0, 6));
      onPredicted();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(null);
    }
  }

  async function runProfile() {
    setBusy("profile");
    setError(null);
    try {
      const rows = Array.from({ length: 24 }, (_, hour) => toModelFeatures({ ...conditions, hour }));
      const response = await predict(rows);
      setProfile({
        hours: response.predictions.map((item, hour) => ({ hour, rentals: Math.max(0, item.prediction) })),
        forHour: conditions.hour,
      });
      onPredicted();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(null);
    }
  }

  const level = result ? demandLevel(result.rentals) : null;

  return (
    <div className="predict-grid">
      <div className="stack">
        <Card title="Start from a scenario">
          <div className="presets">
            {PRESETS.map((preset) => (
              <button
                key={preset.name}
                type="button"
                className="preset"
                onClick={() => setConditions((previous) => ({ ...previous, ...preset.conditions }))}
              >
                <strong>{preset.name}</strong>
                <span>{preset.description}</span>
              </button>
            ))}
          </div>
        </Card>

        <form
          className="card"
          onSubmit={(event) => {
            event.preventDefault();
            void runPrediction();
          }}
        >
          <header className="card-head">
            <h2>When</h2>
            <div className="chips">
              <span className="chip">Season: {SEASONS[seasonOfMonth(conditions.month)]}</span>
              <span className={`chip ${workingDay ? "chip-accent" : ""}`}>
                {workingDay ? "Working day" : "Day off"}
              </span>
            </div>
          </header>

          <div className="form-grid">
            <label className="field">
              <span className="field-label">Month</span>
              <select value={conditions.month} onChange={(event) => set("month", Number(event.target.value))}>
                {MONTHS.map((name, index) => (
                  <option key={name} value={index + 1}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span className="field-label">Day of the week</span>
              <select value={conditions.weekday} onChange={(event) => set("weekday", Number(event.target.value))}>
                {[1, 2, 3, 4, 5, 6, 0].map((day) => (
                  <option key={day} value={day}>
                    {WEEKDAYS[day]}
                  </option>
                ))}
              </select>
            </label>
            <div className="field">
              <span className="field-label">Year</span>
              <Segmented
                label="Year"
                value={conditions.year}
                onChange={(year) => set("year", year)}
                options={YEARS.map((year) => ({ value: year, label: String(year) }))}
              />
              <span className="field-hint">The model was trained on 2011–2012 data.</span>
            </div>
            <div className="field">
              <span className="field-label">Public holiday</span>
              <Segmented
                label="Public holiday"
                value={conditions.holiday ? "yes" : "no"}
                onChange={(value) => set("holiday", value === "yes")}
                options={[
                  { value: "no", label: "No" },
                  { value: "yes", label: "Yes" },
                ]}
              />
            </div>
          </div>

          <SliderField
            label="Hour of the day"
            value={conditions.hour}
            display={formatHour(conditions.hour)}
            unit=""
            min={0}
            max={23}
            step={1}
            onChange={(hour) => set("hour", hour)}
          />

          <header className="card-head sub-head">
            <h2>Weather</h2>
          </header>
          <div className="weather-picker" role="radiogroup" aria-label="Weather">
            {Object.entries(WEATHER).map(([code, weather]) => (
              <button
                key={code}
                type="button"
                role="radio"
                aria-checked={conditions.weather === Number(code)}
                className={conditions.weather === Number(code) ? "active" : ""}
                onClick={() => set("weather", Number(code))}
              >
                <span className="weather-icon" aria-hidden>
                  {weather.icon}
                </span>
                {weather.label}
              </button>
            ))}
          </div>

          <div className="form-grid">
            <SliderField label="Temperature" unit=" °C" {...LIMITS.temperature} value={conditions.temperature} onChange={(v) => set("temperature", v)} />
            <SliderField label="Feels like" unit=" °C" {...LIMITS.feelsLike} value={conditions.feelsLike} onChange={(v) => set("feelsLike", v)} />
            <SliderField label="Humidity" unit=" %" {...LIMITS.humidity} value={conditions.humidity} onChange={(v) => set("humidity", v)} />
            <SliderField label="Wind speed" unit=" km/h" {...LIMITS.wind} value={conditions.wind} onChange={(v) => set("wind", v)} />
          </div>

          <div className="form-actions">
            <button type="submit" className="btn btn-primary btn-lg" disabled={busy !== null}>
              {busy === "predict" ? <Spinner /> : null}
              Predict demand
            </button>
            <button
              type="button"
              className="btn btn-ghost"
              disabled={busy !== null}
              onClick={() => void runProfile()}
            >
              {busy === "profile" ? <Spinner /> : null}
              Show the whole day
            </button>
            <span className="field-hint">The whole-day view sends 24 predictions (one per hour), saved like the others.</span>
          </div>
          {error !== null && <ErrorBox error={error} />}
        </form>
      </div>

      <div className="stack sticky">
        <Card className="result-card">
          {result && level ? (
            <>
              <span className="eyebrow">Estimated rentals in this hour</span>
              <div className="result-value">{formatRentals(result.rentals)}</div>
              <span className={`level level-${level.tone}`}>{level.label} demand</span>
              <p className="muted small">
                {WEEKDAYS[result.conditions.weekday]} {formatHour(result.conditions.hour)}, {MONTHS[result.conditions.month - 1]}{" "}
                {result.conditions.year} · {WEATHER[result.conditions.weather].icon} {result.conditions.temperature} °C
              </p>
              <p className="muted small">
                Model <strong>{result.model}</strong> · {result.at.toLocaleTimeString()}
              </p>
              <details className="details">
                <summary>Features sent to the model</summary>
                <table className="kv">
                  <tbody>
                    {Object.entries(result.features).map(([name, value]) => (
                      <tr key={name}>
                        <th>{name}</th>
                        <td>{value}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </details>
            </>
          ) : (
            <div className="result-empty">
              <span className="result-empty-icon" aria-hidden>
                🚲
              </span>
              <strong>No prediction yet</strong>
              <p className="muted small">Pick a scenario or set the conditions, then press Predict demand.</p>
            </div>
          )}
        </Card>

        {profile && (
          <Card title="Demand across the day" actions={<span className="muted small">same conditions, every hour</span>}>
            <div className="chart-sm">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={profile.hours} margin={{ top: 8, right: 4, left: -18, bottom: 0 }}>
                  <CartesianGrid vertical={false} stroke={colors["--grid"]} />
                  <XAxis dataKey="hour" tick={{ fill: colors["--text-muted"], fontSize: 11 }} tickLine={false} axisLine={false} interval={2} />
                  <YAxis tick={{ fill: colors["--text-muted"], fontSize: 11 }} tickLine={false} axisLine={false} />
                  <Tooltip
                    cursor={{ fill: colors["--grid"] }}
                    contentStyle={{ background: colors["--surface"], border: `1px solid ${colors["--border"]}`, borderRadius: 8, color: colors["--text"] }}
                    labelFormatter={(hour) => formatHour(Number(hour))}
                    formatter={(value) => [formatRentals(Number(value)), "rentals"]}
                  />
                  <Bar dataKey="rentals" radius={[4, 4, 0, 0]}>
                    {profile.hours.map((item) => (
                      <Cell key={item.hour} fill={item.hour === profile.forHour ? colors["--accent"] : colors["--accent-2"]} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
            <p className="muted small">
              Busiest hour: <strong>{formatHour(profile.hours.reduce((a, b) => (b.rentals > a.rentals ? b : a)).hour)}</strong> ·
              whole day ≈ <strong>{formatRentals(profile.hours.reduce((sum, item) => sum + item.rentals, 0))}</strong> rentals
            </p>
          </Card>
        )}

        {history.length > 1 && (
          <Card title="Compare this session">
            <ul className="compare">
              {history.map((item, index) => (
                <li key={item.at.getTime()} className={index === 0 ? "latest" : ""}>
                  <span>
                    {WEATHER[item.conditions.weather].icon} {WEEKDAYS[item.conditions.weekday].slice(0, 3)}{" "}
                    {formatHour(item.conditions.hour)} · {MONTHS[item.conditions.month - 1].slice(0, 3)} · {item.conditions.temperature} °C
                  </span>
                  <strong>{formatRentals(item.rentals)}</strong>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
    </div>
  );
}
