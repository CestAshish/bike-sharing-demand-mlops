import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { ModelStatusBadge, useModelStatus } from "./components/ModelStatusBadge";
import PredictPage from "./pages/PredictPage";
import HistoryPage from "./pages/HistoryPage";

export default function App() {
  const { state, refresh } = useModelStatus();

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden>
            🚲
          </span>
          <div>
            <strong>Bike Demand</strong>
            <small>Hourly rental forecasts</small>
          </div>
        </div>
        <nav className="nav">
          <NavLink to="/predict">Predict</NavLink>
          <NavLink to="/history">Past predictions</NavLink>
        </nav>
        <ModelStatusBadge state={state} onRefresh={refresh} />
      </header>

      <main className="content">
        <Routes>
          <Route path="/" element={<Navigate to="/predict" replace />} />
          <Route path="/predict" element={<PredictPage onPredicted={refresh} />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="*" element={<Navigate to="/predict" replace />} />
        </Routes>
      </main>
    </div>
  );
}
