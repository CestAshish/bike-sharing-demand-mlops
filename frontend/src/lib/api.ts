import type { ModelFeatures } from "./features";

// Same-origin "/api" by default: nginx (Docker) or Vite (dev) forwards it to
// FastAPI, so the browser never needs CORS.
export const API_BASE_URL: string =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "/api";

export type Source = "webapp" | "scheduled";

export interface PredictionItem {
  prediction: number;
  features: ModelFeatures;
}

export interface PredictionResponse {
  model_name: string;
  model_version: string;
  predictions: PredictionItem[];
}

export interface PastPrediction {
  id: number;
  prediction: number;
  source: Source;
  model_name: string;
  model_version: string | null;
  features: Partial<ModelFeatures>;
  created_at: string;
}

export interface ModelStatus {
  loaded: boolean;
  model_name?: string | null;
  model_version?: string | null;
  run_id?: string | null;
  loaded_at?: string | null;
  error?: string | null;
}

export type ApiErrorKind = "offline" | "no-model" | "invalid" | "server";

export class ApiError extends Error {
  constructor(public kind: ApiErrorKind, message: string, public status?: number) {
    super(message);
  }
}

interface ValidationDetail {
  loc?: (string | number)[];
  msg?: string;
}

function describeDetail(detail: unknown): string | null {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    return (detail as ValidationDetail[])
      .slice(0, 5)
      .map((item) => {
        const loc = (item.loc ?? []).filter((part) => part !== "body");
        // ["features", 3, "temp"] -> "Row 4 · temp"
        if (loc[0] === "features" && typeof loc[1] === "number") {
          return `Row ${loc[1] + 1} · ${loc.slice(2).join(".")}: ${item.msg ?? "invalid value"}`;
        }
        return `${loc.join(".")}: ${item.msg ?? "invalid value"}`;
      })
      .join("\n");
  }
  return null;
}

async function request<T>(path: string, init: RequestInit = {}, timeoutMs = 15000): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      signal: controller.signal,
      headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
    });
  } catch {
    throw new ApiError(
      "offline",
      controller.signal.aborted
        ? "The prediction API did not answer in time."
        : "The prediction API is not reachable. Is the api container running?",
    );
  } finally {
    window.clearTimeout(timer);
  }

  if (!response.ok) {
    let detail: string | null = null;
    try {
      detail = describeDetail((await response.json()).detail);
    } catch {
      detail = null;
    }
    // Proxies answer 502/504 when FastAPI itself is down.
    if (response.status === 502 || response.status === 504) {
      throw new ApiError("offline", "The prediction API is not reachable. Is the api container running?", response.status);
    }
    if (response.status === 503) {
      throw new ApiError(
        "no-model",
        detail ?? "No champion model is loaded yet. Run the bootstrap or the training DAG.",
        503,
      );
    }
    if (response.status === 422 || response.status === 400) {
      throw new ApiError("invalid", detail ?? "The API rejected the input.", response.status);
    }
    throw new ApiError("server", detail ?? `The API failed (${response.status}).`, response.status);
  }
  return response.json() as Promise<T>;
}

export function predict(rows: ModelFeatures[], timeoutMs = 30000): Promise<PredictionResponse> {
  return request<PredictionResponse>(
    "/predict",
    { method: "POST", body: JSON.stringify({ features: rows, source: "webapp" }) },
    timeoutMs,
  );
}

export interface HistoryFilters {
  source: "all" | Source;
  startDate?: string; // yyyy-mm-dd
  endDate?: string;
  modelVersion?: string;
  limit: number;
}

export async function pastPredictions(filters: HistoryFilters): Promise<PastPrediction[]> {
  const params = new URLSearchParams({ source: filters.source, limit: String(filters.limit) });
  if (filters.startDate) params.set("start_date", `${filters.startDate}T00:00:00`);
  if (filters.endDate) params.set("end_date", `${filters.endDate}T23:59:59`);
  if (filters.modelVersion) params.set("model_version", filters.modelVersion);
  const body = await request<{ predictions: PastPrediction[] }>(`/past-predictions?${params}`);
  return body.predictions;
}

export function modelStatus(): Promise<ModelStatus> {
  return request<ModelStatus>("/model-status", {}, 5000);
}
