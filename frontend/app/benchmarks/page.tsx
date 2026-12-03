"use client";

import { useEffect, useState } from "react";
import { api, ApiError, type BenchmarkRunReport, type EvaluationRow } from "@/lib/api";
import { ErrorState, LoadingState, EmptyState } from "@/components/States";

export default function BenchmarksPage() {
  const [scenarioId, setScenarioId] = useState("");
  const [modelId, setModelId] = useState("llama3.2:3b");
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [runReports, setRunReports] = useState<BenchmarkRunReport[] | null>(null);

  const [history, setHistory] = useState<EvaluationRow[] | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);

  function loadHistory() {
    setHistoryError(null);
    api
      .listEvaluations()
      .then(setHistory)
      .catch((e) =>
        setHistoryError(e instanceof ApiError ? e.message : "failed to load evaluation history"),
      );
  }

  useEffect(loadHistory, []);

  async function run(e: React.FormEvent) {
    e.preventDefault();
    setRunning(true);
    setRunError(null);
    try {
      const reports = await api.runBenchmark(scenarioId || null, modelId);
      setRunReports(reports);
      loadHistory();
    } catch (err) {
      setRunError(err instanceof ApiError ? err.message : "benchmark run failed");
    } finally {
      setRunning(false);
    }
  }

  const byScenario = new Map<string, EvaluationRow[]>();
  for (const row of history ?? []) {
    byScenario.set(row.scenario_id, [...(byScenario.get(row.scenario_id) ?? []), row]);
  }

  return (
    <div className="stack">
      <h1>Benchmarks &amp; evaluation history</h1>

      <section className="card">
        <h2>Run a benchmark</h2>
        <p className="muted">
          Runs a real fault-injected investigation against the OTel Demo. This is a live,
          synchronous call — it can take a while.
        </p>
        <form onSubmit={run} className="row" style={{ alignItems: "flex-end" }}>
          <div className="field" style={{ flex: 1 }}>
            <label htmlFor="scenario-id">Scenario ID (blank = all)</label>
            <input
              id="scenario-id"
              value={scenarioId}
              onChange={(e) => setScenarioId(e.target.value)}
              placeholder="all golden scenarios"
            />
          </div>
          <div className="field" style={{ flex: 1 }}>
            <label htmlFor="model-id">Model ID</label>
            <input id="model-id" value={modelId} onChange={(e) => setModelId(e.target.value)} />
          </div>
          <button type="submit" className="primary" disabled={running}>
            {running ? "Running…" : "Run"}
          </button>
        </form>
        {runError && <ErrorState message={runError} />}
        {runReports && (
          <div className="stack" style={{ marginTop: "0.8rem" }}>
            {runReports.map((r) => (
              <div key={r.scenario_id} className="card">
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <strong>{r.scenario_id}</strong>
                  <span className={`badge ${r.status}`}>{r.status}</span>
                </div>
                {r.error && <p style={{ color: "var(--danger)" }}>{r.error}</p>}
                {r.metrics.length > 0 && (
                  <table>
                    <thead>
                      <tr>
                        <th scope="col">Metric</th>
                        <th scope="col">Value</th>
                        <th scope="col">Passed</th>
                      </tr>
                    </thead>
                    <tbody>
                      {r.metrics.map((m) => (
                        <tr key={m.metric_name}>
                          <td>{m.metric_name}</td>
                          <td>{m.value.toFixed(3)}</td>
                          <td>{m.passed === null ? "—" : m.passed ? "yes" : "no"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="card">
        <h2>Evaluation history</h2>
        {historyError && <ErrorState message={historyError} onRetry={loadHistory} />}
        {!history && !historyError && <LoadingState />}
        {history && history.length === 0 && (
          <EmptyState message="No evaluation history recorded yet (database not configured, or no benchmarks have been run)." />
        )}
        {history && history.length > 0 && (
          <div className="stack">
            {Array.from(byScenario.entries()).map(([scenario, rows]) => (
              <div key={scenario}>
                <h3>{scenario}</h3>
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Policy</th>
                      <th scope="col">Metric</th>
                      <th scope="col">Value</th>
                      <th scope="col">Passed</th>
                      <th scope="col">Recorded</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => (
                      <tr key={row.id}>
                        <td>{row.policy_name}</td>
                        <td>{row.metric_name}</td>
                        <td>{row.value.toFixed(3)}</td>
                        <td>{row.passed === null ? "—" : row.passed ? "yes" : "no"}</td>
                        <td className="muted">{new Date(row.recorded_at).toLocaleString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
