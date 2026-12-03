"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type AgentState } from "@/lib/api";
import { getRecentTasks, type RecentTask } from "@/lib/recentTasks";
import { StatusBadge } from "@/components/StatusBadge";
import { ErrorState, LoadingState, EmptyState } from "@/components/States";

interface HealthReport {
  status: string;
  version: string;
  components: { name: string; status: string; detail?: string | null }[];
}

export default function OverviewPage() {
  const [health, setHealth] = useState<HealthReport | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [recent, setRecent] = useState<RecentTask[]>([]);
  const [states, setStates] = useState<Record<string, AgentState | "error">>({});

  useEffect(() => {
    api
      .health()
      .then((h) => setHealth(h as HealthReport))
      .catch((e) => setHealthError(e instanceof Error ? e.message : "failed to load"));
    const tasks = getRecentTasks();
    setRecent(tasks);
    for (const t of tasks) {
      api
        .getAgentTask(t.task_id)
        .then((state) => setStates((prev) => ({ ...prev, [t.task_id]: state })))
        .catch(() => setStates((prev) => ({ ...prev, [t.task_id]: "error" })));
    }
  }, []);

  return (
    <div className="stack">
      <h1>AgentForge Dashboard</h1>

      <section className="card" aria-labelledby="health-heading">
        <h2 id="health-heading">System health</h2>
        {healthError && <ErrorState message={healthError} />}
        {!health && !healthError && <LoadingState />}
        {health && (
          <div className="row" style={{ marginTop: "0.5rem" }}>
            <StatusBadge status={health.status} />
            <span className="muted">v{health.version}</span>
            {health.components.map((c) => (
              <span key={c.name} className="row" style={{ gap: "0.3rem" }}>
                <span>{c.name}:</span>
                <StatusBadge status={c.status} />
              </span>
            ))}
          </div>
        )}
      </section>

      <section className="card" aria-labelledby="recent-heading">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2 id="recent-heading">Recent tasks (this browser)</h2>
          <Link href="/tasks/new">
            <button className="primary">New task</button>
          </Link>
        </div>
        {recent.length === 0 ? (
          <EmptyState message="No tasks created from this browser yet. Start one in the Playground." />
        ) : (
          <table aria-label="Recent tasks">
            <thead>
              <tr>
                <th scope="col">Goal</th>
                <th scope="col">Created</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((t) => {
                const state = states[t.task_id];
                return (
                  <tr key={t.task_id}>
                    <td>
                      <Link href={`/tasks/${t.task_id}`}>{t.goal || t.task_id}</Link>
                    </td>
                    <td className="muted">{new Date(t.created_at).toLocaleString()}</td>
                    <td>
                      {!state && <span className="muted">loading…</span>}
                      {state === "error" && <span className="muted">unavailable</span>}
                      {state && state !== "error" && <StatusBadge status={state.status} />}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
