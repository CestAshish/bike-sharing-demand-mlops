import { useCallback, useEffect, useState } from "react";
import { ApiError, modelStatus, type ModelStatus } from "../lib/api";
import { formatDateTime } from "../lib/format";

type State =
  | { kind: "loading" }
  | { kind: "ok"; status: ModelStatus }
  | { kind: "error"; error: ApiError | Error };

// Polls /model-status so a promotion by the training DAG shows up without a
// page reload.
export function useModelStatus(intervalMs = 20000) {
  const [state, setState] = useState<State>({ kind: "loading" });

  const refresh = useCallback(async () => {
    try {
      setState({ kind: "ok", status: await modelStatus() });
    } catch (error) {
      setState({ kind: "error", error: error as Error });
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), intervalMs);
    return () => window.clearInterval(timer);
  }, [refresh, intervalMs]);

  return { state, refresh };
}

export function ModelStatusBadge({ state, onRefresh }: { state: State; onRefresh: () => void }) {
  let tone = "muted";
  let title = "Checking model…";
  let detail = "";

  if (state.kind === "error") {
    tone = "bad";
    title = "API offline";
    detail = state.error.message;
  } else if (state.kind === "ok" && !state.status.loaded) {
    tone = "warn";
    title = "No model loaded";
    detail = state.status.error ?? "Run the bootstrap or the training DAG.";
  } else if (state.kind === "ok") {
    tone = "good";
    title = `${state.status.model_name} v${state.status.model_version}`;
    detail = state.status.loaded_at ? `@champion · loaded ${formatDateTime(state.status.loaded_at)}` : "@champion";
  }

  return (
    <button type="button" className={`model-badge tone-${tone}`} onClick={onRefresh} title={`${detail}\nClick to refresh`}>
      <span className="dot" aria-hidden />
      <span className="model-badge-text">
        <strong>{title}</strong>
        {detail && <small>{detail}</small>}
      </span>
    </button>
  );
}
