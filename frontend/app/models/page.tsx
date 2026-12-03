"use client";

import { useEffect, useState } from "react";
import { api, ApiError, type AgentState, type ModelsResponse } from "@/lib/api";
import { ErrorState, LoadingState } from "@/components/States";
import { StatusBadge } from "@/components/StatusBadge";

export default function ModelsPage() {
  const [registry, setRegistry] = useState<ModelsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [taskId, setTaskId] = useState("");
  const [taskState, setTaskState] = useState<AgentState | null>(null);
  const [taskError, setTaskError] = useState<string | null>(null);
  const [lookingUp, setLookingUp] = useState(false);

  useEffect(() => {
    api
      .listModels()
      .then(setRegistry)
      .catch((e) => setError(e instanceof ApiError ? e.message : "failed to load models"));
  }, []);

  async function lookupTask(e: React.FormEvent) {
    e.preventDefault();
    setLookingUp(true);
    setTaskError(null);
    setTaskState(null);
    try {
      setTaskState(await api.getAgentTask(taskId));
    } catch (err) {
      setTaskError(err instanceof ApiError ? err.message : "failed to load task");
    } finally {
      setLookingUp(false);
    }
  }

  if (error) return <ErrorState message={error} />;
  if (!registry) return <LoadingState label="Loading model registry…" />;

  return (
    <div className="stack">
      <h1>Models &amp; cost analytics</h1>

      <section className="card">
        <h2>Model capability registry</h2>
        <table>
          <thead>
            <tr>
              <th scope="col">Model ID</th>
              <th scope="col">Provider</th>
              <th scope="col">Deployment</th>
              <th scope="col">Context</th>
              <th scope="col">Input $/1k</th>
              <th scope="col">Output $/1k</th>
            </tr>
          </thead>
          <tbody>
            {registry.models.map((m) => (
              <tr key={m.model_id}>
                <td>{m.model_id}</td>
                <td>{m.provider_name}</td>
                <td>{m.deployment_type}</td>
                <td>{m.context_window_tokens.toLocaleString()}</td>
                <td>{m.input_price_per_1k_tokens ?? "local"}</td>
                <td>{m.output_price_per_1k_tokens ?? "local"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card">
        <h2>Routing policies</h2>
        <table>
          <thead>
            <tr>
              <th scope="col">Route</th>
              <th scope="col">Model fallback chain</th>
            </tr>
          </thead>
          <tbody>
            {registry.routes.map((r) => (
              <tr key={r.name}>
                <td>{r.name}</td>
                <td>{r.model_ids.join(" → ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card">
        <h2>Budget-policy tiers</h2>
        <table>
          <thead>
            <tr>
              <th scope="col">Tier</th>
              <th scope="col">Model ID</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(registry.tiers).map(([tier, modelId]) => (
              <tr key={tier}>
                <td>{tier}</td>
                <td>{modelId}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card">
        <h2>Per-task cost lookup</h2>
        <p className="muted">
          There is no cross-task cost ledger — only the real `budget_spent` figures recorded on
          each task. Look one up by ID.
        </p>
        <form onSubmit={lookupTask} className="row" style={{ alignItems: "flex-end" }}>
          <div className="field" style={{ flex: 1 }}>
            <label htmlFor="task-id-lookup">Task ID</label>
            <input
              id="task-id-lookup"
              value={taskId}
              onChange={(e) => setTaskId(e.target.value)}
              required
            />
          </div>
          <button type="submit" className="primary" disabled={lookingUp}>
            {lookingUp ? "Looking up…" : "Look up"}
          </button>
        </form>
        {taskError && <ErrorState message={taskError} />}
        {taskState && (
          <div className="card" style={{ marginTop: "0.8rem" }}>
            <div className="row" style={{ justifyContent: "space-between" }}>
              <strong>{taskState.task_id}</strong>
              <StatusBadge status={taskState.status} />
            </div>
            <p>
              Spent ${taskState.budget.spent_usd} of ${taskState.budget.total_usd} ·{" "}
              {taskState.budget.spent_tokens.toLocaleString()} /{" "}
              {taskState.budget.total_tokens.toLocaleString()} tokens ·{" "}
              {taskState.budget.spent_steps}/{taskState.budget.max_steps} steps
            </p>
          </div>
        )}
      </section>
    </div>
  );
}
