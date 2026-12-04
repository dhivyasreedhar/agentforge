"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  Controls,
  type Edge,
  type Node,
  ReactFlow,
  type NodeProps,
  Handle,
  Position,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  api,
  ApiError,
  extractIncidentReport,
  subscribeToTaskEvents,
  type AgentState,
  type ExecutionEvent,
  type PlanStep,
} from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";
import { ErrorState, LoadingState } from "@/components/States";

const STATUS_COLORS: Record<string, string> = {
  pending: "#8a8a93",
  ready: "#2b5fd9",
  running: "#9a6300",
  done: "#1a7f45",
  failed: "#b4231f",
  skipped: "#8a8a93",
  awaiting_approval: "#9a6300",
};

function StepNode({ data }: NodeProps<Node<{ step: PlanStep }>>) {
  const { step } = data;
  return (
    <div
      style={{
        border: `2px solid ${STATUS_COLORS[step.status] ?? "#8a8a93"}`,
        borderRadius: 8,
        padding: "0.5rem 0.7rem",
        background: "var(--background)",
        minWidth: 160,
        fontSize: "0.8rem",
      }}
    >
      <Handle type="target" position={Position.Top} />
      <strong>{step.tool_name ?? step.kind}</strong>
      <div className="muted" style={{ marginTop: 2 }}>
        {step.description.slice(0, 80)}
      </div>
      <div style={{ marginTop: 4 }}>
        <StatusBadge status={step.status} />
      </div>
      <Handle type="source" position={Position.Bottom} />
    </div>
  );
}

const nodeTypes = { step: StepNode };

function planToGraph(state: AgentState): { nodes: Node[]; edges: Edge[] } {
  const steps = state.plan.steps;
  const depthByStep = new Map<string, number>();
  const dependents = new Map<string, string[]>();
  for (const dep of state.plan.dependencies) {
    dependents.set(dep.depends_on_step_id, [
      ...(dependents.get(dep.depends_on_step_id) ?? []),
      dep.step_id,
    ]);
  }
  const roots = steps.filter(
    (s) => !state.plan.dependencies.some((d) => d.step_id === s.step_id),
  );
  const queue: [string, number][] = roots.map((s) => [s.step_id, 0]);
  while (queue.length > 0) {
    const [stepId, depth] = queue.shift()!;
    depthByStep.set(stepId, Math.max(depth, depthByStep.get(stepId) ?? 0));
    for (const child of dependents.get(stepId) ?? []) {
      queue.push([child, depth + 1]);
    }
  }

  const columnCounts = new Map<number, number>();
  const nodes: Node[] = steps.map((step) => {
    const depth = depthByStep.get(step.step_id) ?? 0;
    const column = columnCounts.get(depth) ?? 0;
    columnCounts.set(depth, column + 1);
    return {
      id: step.step_id,
      type: "step",
      position: { x: depth * 220, y: column * 110 },
      data: { step },
    };
  });

  const edges: Edge[] = state.plan.dependencies.map((dep) => ({
    id: `${dep.depends_on_step_id}-${dep.step_id}`,
    source: dep.depends_on_step_id,
    target: dep.step_id,
  }));

  return { nodes, edges };
}

export function TaskDetailClient({ taskId }: { taskId: string }) {
  const [state, setState] = useState<AgentState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [events, setEvents] = useState<ExecutionEvent[]>([]);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionPending, setActionPending] = useState(false);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const unsubscribeRef = useRef<(() => void) | null>(null);

  const load = useCallback(async () => {
    try {
      const [fetchedState, fetchedEvents] = await Promise.all([
        api.getAgentTask(taskId),
        api.listAgentTaskEvents(taskId),
      ]);
      setState(fetchedState);
      setEvents(fetchedEvents);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "failed to load task");
    }
  }, [taskId]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    const unsubscribe = subscribeToTaskEvents(
      taskId,
      (event) => {
        setEvents((prev) => (prev.some((e) => e.event_id === event.event_id) ? prev : [...prev, event]));
        load();
      },
      (message) => setStreamError(message),
    );
    unsubscribeRef.current = unsubscribe;
    return unsubscribe;
  }, [taskId, load]);

  // Once the task reaches a terminal status, nothing will ever publish another
  // event for it — close the live connection instead of leaving it open (server
  // and client both) for as long as this page stays mounted.
  useEffect(() => {
    if (!state) return;
    const terminal = !(
      state.status === "running" ||
      state.status === "awaiting_approval" ||
      state.status === "pending"
    );
    if (terminal) unsubscribeRef.current?.();
  }, [state]);

  useEffect(() => {
    if (!streamError) return;
    pollRef.current = setInterval(load, 4000);
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [streamError, load]);

  const graph = useMemo(() => (state ? planToGraph(state) : null), [state]);
  const incidentReport = useMemo(() => (state ? extractIncidentReport(state) : null), [state]);
  const pendingStep = useMemo(
    () => state?.plan.steps.find((s) => s.status === "awaiting_approval") ?? null,
    [state],
  );
  const isActive = state?.status === "running" || state?.status === "awaiting_approval" || state?.status === "pending";

  async function runAction(action: () => Promise<AgentState>) {
    setActionPending(true);
    setActionError(null);
    try {
      const next = await action();
      setState(next);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "action failed");
    } finally {
      setActionPending(false);
    }
  }

  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!state) return <LoadingState label="Loading task…" />;

  return (
    <div className="stack">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1>Task {taskId}</h1>
        <StatusBadge status={state.status} />
      </div>
      {streamError && (
        <p className="muted" role="status">
          Live stream unavailable ({streamError}) — polling every 4s instead.
        </p>
      )}

      <section className="card">
        <h2>Goal</h2>
        <p>{state.plan.goal}</p>
        <div className="row" style={{ marginTop: "0.5rem" }}>
          <span className="muted">Strategy: {state.strategy}</span>
          <span className="muted">Model: {state.model_id}</span>
          <span className="muted">
            Budget: ${state.budget.spent_usd} / ${state.budget.total_usd}, {state.budget.spent_steps}/
            {state.budget.max_steps} steps
          </span>
        </div>
      </section>

      {pendingStep && (
        <section className="card" role="region" aria-label="Pending approval">
          <h2>Approval required</h2>
          <p>
            Step <code>{pendingStep.step_id}</code> wants to call{" "}
            <strong>{pendingStep.tool_name}</strong>.
          </p>
          <pre>{JSON.stringify(pendingStep.tool_arguments, null, 2)}</pre>
          <div className="row">
            <button
              className="primary"
              disabled={actionPending}
              onClick={() => runAction(() => api.approveAgentTaskStep(taskId))}
            >
              Approve
            </button>
            <button
              className="danger"
              disabled={actionPending}
              onClick={() => runAction(() => api.rejectAgentTaskStep(taskId))}
            >
              Reject
            </button>
          </div>
          {actionError && <ErrorState message={actionError} />}
        </section>
      )}

      {isActive && !pendingStep && (
        <div className="row">
          <button
            className="danger"
            disabled={actionPending}
            onClick={() => runAction(() => api.cancelAgentTask(taskId))}
          >
            Cancel task
          </button>
        </div>
      )}

      <section className="card" aria-label="Execution plan graph">
        <h2>Execution graph</h2>
        {graph && graph.nodes.length > 0 ? (
          <div style={{ height: 360, border: "1px solid var(--border)", borderRadius: 8 }}>
            <ReactFlow
              nodes={graph.nodes}
              edges={graph.edges}
              nodeTypes={nodeTypes}
              fitView
              nodesDraggable={false}
              nodesConnectable={false}
            >
              <Background />
              <Controls showInteractive={false} />
            </ReactFlow>
          </div>
        ) : (
          <p className="muted">No plan steps yet.</p>
        )}
      </section>

      {incidentReport && (
        <section className="card" aria-label="Incident report">
          <h2>Incident report</h2>
          <p>
            <strong>Confidence:</strong> {(incidentReport.confidence * 100).toFixed(0)}%
          </p>
          <h3>Symptoms</h3>
          <ul>
            {incidentReport.symptoms.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
          <h3>Affected services</h3>
          <p>{incidentReport.affected_services.join(", ")}</p>
          <h3>Observations</h3>
          <ul>
            {incidentReport.observations.map((o, i) => (
              <li key={i}>{o}</li>
            ))}
          </ul>
          {incidentReport.alternative_explanations.length > 0 && (
            <>
              <h3>Alternative explanations</h3>
              <ul>
                {incidentReport.alternative_explanations.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </>
          )}
          <h3>Recommended remediation</h3>
          <p>{incidentReport.recommended_remediation}</p>
        </section>
      )}

      {state.evidence.length > 0 && (
        <section className="card">
          <h2>Evidence</h2>
          <ul>
            {state.evidence.map((e) => (
              <li key={e.evidence_id}>
                {e.content} — <span className="muted">{e.citation}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="card">
        <h2>Events</h2>
        {events.length === 0 ? (
          <p className="muted">No events yet.</p>
        ) : (
          <ul className="stack" style={{ gap: "0.3rem" }}>
            {events.map((e) => (
              <li key={e.event_id} style={{ fontSize: "0.85rem" }}>
                <span className="muted">{new Date(e.occurred_at).toLocaleTimeString()}</span>{" "}
                <strong>{e.event_type}</strong> — {e.summary}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
