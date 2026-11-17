import { useSearchParams } from "react-router-dom";
import { Segmented } from "../components/ui";
import SinglePrediction from "./SinglePrediction";
import BatchPrediction from "./BatchPrediction";

type Mode = "single" | "batch";

export default function PredictPage({ onPredicted }: { onPredicted: () => void }) {
  const [params, setParams] = useSearchParams();
  const mode: Mode = params.get("mode") === "batch" ? "batch" : "single";

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Predict demand</h1>
          <p className="muted">
            Estimate how many bikes will be rented in one hour. Every prediction is saved and appears under Past
            predictions as <code>webapp</code>.
          </p>
        </div>
        <Segmented<Mode>
          label="Prediction mode"
          value={mode}
          onChange={(next) => setParams(next === "batch" ? { mode: "batch" } : {}, { replace: true })}
          options={[
            { value: "single", label: "Single" },
            { value: "batch", label: "Batch (CSV)" },
          ]}
        />
      </div>

      {/* Both stay mounted so switching tabs keeps form, file and results. */}
      <div hidden={mode !== "single"}>
        <SinglePrediction onPredicted={onPredicted} />
      </div>
      <div hidden={mode !== "batch"}>
        <BatchPrediction onPredicted={onPredicted} />
      </div>
    </div>
  );
}
