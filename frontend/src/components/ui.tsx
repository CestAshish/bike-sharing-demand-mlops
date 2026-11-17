import type { ReactNode } from "react";
import { ApiError } from "../lib/api";

export function Card(props: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${props.className ?? ""}`}>
      {(props.title || props.actions) && (
        <header className="card-head">
          {props.title && <h2>{props.title}</h2>}
          {props.actions && <div className="card-actions">{props.actions}</div>}
        </header>
      )}
      {props.children}
    </section>
  );
}

export function Segmented<T extends string | number>(props: {
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (value: T) => void;
  label?: string;
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={props.label}>
      {props.options.map((option) => (
        <button
          key={String(option.value)}
          type="button"
          role="radio"
          aria-checked={option.value === props.value}
          title={option.title}
          className={option.value === props.value ? "active" : ""}
          onClick={() => props.onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function SliderField(props: {
  label: string;
  value: number;
  unit: string;
  min: number;
  max: number;
  step: number;
  onChange: (value: number) => void;
  hint?: string;
  display?: string;
}) {
  return (
    <label className="field slider-field">
      <span className="field-label">
        {props.label}
        <strong>
          {props.display ?? props.value}
          <small>{props.unit}</small>
        </strong>
      </span>
      <input
        type="range"
        min={props.min}
        max={props.max}
        step={props.step}
        value={props.value}
        onChange={(event) => props.onChange(Number(event.target.value))}
        style={{ ["--fill" as string]: `${((props.value - props.min) / (props.max - props.min)) * 100}%` }}
      />
      {props.hint && <span className="field-hint">{props.hint}</span>}
    </label>
  );
}

export function Kpi(props: { label: string; value: ReactNode; sub?: ReactNode; tone?: string }) {
  return (
    <div className={`kpi ${props.tone ? `tone-${props.tone}` : ""}`}>
      <span className="kpi-label">{props.label}</span>
      <span className="kpi-value">{props.value}</span>
      {props.sub && <span className="kpi-sub">{props.sub}</span>}
    </div>
  );
}

export function ErrorBox(props: { error: unknown; onRetry?: () => void }) {
  const error = props.error;
  const kind = error instanceof ApiError ? error.kind : "server";
  const titles: Record<string, string> = {
    offline: "API unreachable",
    "no-model": "No model loaded",
    invalid: "Invalid input",
    server: "Something went wrong",
  };
  const message = error instanceof Error ? error.message : String(error);
  return (
    <div className="alert alert-error" role="alert">
      <div>
        <strong>{titles[kind]}</strong>
        <p className="pre">{message}</p>
      </div>
      {props.onRetry && (
        <button type="button" className="btn btn-ghost" onClick={props.onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function Empty(props: { icon?: string; title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-icon" aria-hidden>
        {props.icon ?? "🚲"}
      </div>
      <strong>{props.title}</strong>
      {props.children && <p>{props.children}</p>}
    </div>
  );
}

export function Spinner() {
  return <span className="spinner" aria-hidden />;
}
