/**
 * Typed fetch client for AgentForge's `/v1/*` API. Every type here mirrors a real
 * Pydantic model in `src/agentforge/core/models.py` (or the thin response shape a
 * specific `api/v1/*` route returns) 1:1 — kept honest by the backend's own tests,
 * not by any codegen tool. No field here is invented; if the backend doesn't return
 * it, it isn't typed here.
 */

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") ?? "http://localhost:8000";

const TOKEN_STORAGE_KEY = "agentforge.api_token";

export function getApiToken(): string {
  if (typeof window === "undefined") return "";
  return window.localStorage.getItem(TOKEN_STORAGE_KEY) ?? "";
}

export function setApiToken(token: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getApiToken();
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail ?? detail;
    } catch {
      // non-JSON error body — fall back to statusText
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

// ---------------------------------------------------------------------------
// Shared core model types (core/models.py)
// ---------------------------------------------------------------------------

export type AgentStrategy = "react" | "plan_and_execute" | "planner_executor_verifier";
export type AgentRunStatus =
  | "pending"
  | "running"
  | "awaiting_approval"
  | "done"
  | "failed"
  | "cancelled"
  | "budget_exhausted";
export type PlanStepStatus =
  | "pending"
  | "ready"
  | "running"
  | "done"
  | "failed"
  | "skipped"
  | "awaiting_approval";
export type PlanStepKind = "tool_call" | "model_call";
export type ExecutionEventType =
  | "task_started"
  | "plan_created"
  | "plan_revised"
  | "step_started"
  | "step_succeeded"
  | "step_failed"
  | "step_awaiting_approval"
  | "approval_granted"
  | "approval_denied"
  | "verification_completed"
  | "task_completed"
  | "task_failed"
  | "task_cancelled";

export interface Budget {
  total_tokens: number;
  total_usd: string;
  total_seconds: number;
  max_steps: number;
  spent_tokens: number;
  spent_usd: string;
  spent_seconds: number;
  spent_steps: number;
}

export interface StepDependency {
  step_id: string;
  depends_on_step_id: string;
}

export interface PlanStep {
  step_id: string;
  description: string;
  kind: PlanStepKind;
  tool_name: string | null;
  tool_arguments: Record<string, unknown> | null;
  status: PlanStepStatus;
}

export interface ExecutionPlan {
  plan_id: string;
  goal: string;
  steps: PlanStep[];
  dependencies: StepDependency[];
  version: number;
}

export interface EvidenceReference {
  evidence_id: string;
  source_step_id: string;
  source_kind: string;
  content: string;
  citation: string;
}

export interface AgentState {
  task_id: string;
  status: AgentRunStatus;
  plan: ExecutionPlan;
  budget: Budget;
  strategy: AgentStrategy;
  model_id: string;
  max_replan_rounds: number;
  created_at: string;
  evidence: EvidenceReference[];
  step_results: Record<string, Record<string, unknown>>;
  replan_rounds_used: number;
  updated_at: string;
}

export interface ExecutionEvent {
  event_id: string;
  task_id: string;
  event_type: ExecutionEventType;
  occurred_at: string;
  step_id: string | null;
  summary: string;
  data: Record<string, unknown>;
}

export interface IncidentReport {
  symptoms: string[];
  affected_services: string[];
  observations: string[];
  alternative_explanations: string[];
  confidence: number;
  recommended_remediation: string;
  scenario_id: string | null;
}

/** Finds the `generate_incident_report` step's output in a state, same logic as
 * `evaluation.metrics.extract_incident_report` — there is no separate backend
 * endpoint for this, since `IncidentReport` lives in `AgentState.step_results`.
 */
export function extractIncidentReport(state: AgentState): IncidentReport | null {
  const step = state.plan.steps.find(
    (s) => s.tool_name === "generate_incident_report" && s.status === "done",
  );
  if (!step) return null;
  const output = state.step_results[step.step_id];
  if (!output) return null;
  return output as unknown as IncidentReport;
}

export type ToolPermissionLevel = "read_only" | "write";
export type ToolSourceKind = "python_function" | "openapi" | "mcp";

export interface ToolPermission {
  level: ToolPermissionLevel;
  requires_approval: boolean;
  network_access: string;
  allowed_hosts: string[];
}

export interface ToolDefinition {
  name: string;
  description: string;
  source_kind: ToolSourceKind;
  input_schema: Record<string, unknown>;
  output_schema: Record<string, unknown> | null;
  permission: ToolPermission;
  idempotent: boolean;
  timeout_seconds: number;
  max_retries: number;
  tags: string[];
}

export interface ToolError {
  code: string;
  message: string;
  retryable: boolean;
  details: Record<string, unknown>;
}

export interface ToolResult {
  invocation_id: string;
  tool_name: string;
  ok: boolean;
  output: Record<string, unknown>;
  error: ToolError | null;
  latency_seconds: number;
  attempt: number;
  idempotent_hit: boolean;
  resolved_refs: Record<string, string>;
}

export interface ToolExecutionTrace {
  invocation_id: string;
  tool_name: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  attempt: number;
  redacted_arguments: Record<string, unknown>;
  error: ToolError | null;
}

export interface ToolInvokeResponse {
  result: ToolResult;
  traces: ToolExecutionTrace[];
}

export interface RetrievalResult {
  chunk_id: string;
  document_id: string;
  content: string;
  source_location: string;
  source_revision: string | null;
  document_type: string;
  heading_context: string[];
  dense_score: number | null;
  sparse_score: number | null;
  fused_score: number | null;
  rerank_score: number | null;
  retrieval_rank: number;
  strategy: string;
  hop: number;
}

export type RetrievalStrategyName =
  | "dense"
  | "sparse"
  | "hybrid"
  | "reranked"
  | "query_decomposition"
  | "multi_hop";

export type MemoryKind = "working" | "session" | "episodic" | "semantic" | "procedural";
export type MemoryRecordStatus = "active" | "superseded" | "expired" | "deleted";

export interface MemoryRecord {
  record_id: string;
  kind: MemoryKind;
  task_id: string | null;
  session_id: string | null;
  tenant_id: string | null;
  content: string;
  metadata: Record<string, unknown>;
  confidence: number;
  source_refs: string[];
  status: MemoryRecordStatus;
  version: number;
  supersedes_record_id: string | null;
  created_at: string;
  updated_at: string;
  expires_at: string | null;
}

export interface DataSource {
  name: string;
  connector_type: string;
  license: string;
  max_items: number | null;
  description: string;
}

export interface IngestionReportSummary {
  source_name: string;
  started_at: string;
  finished_at: string;
  duration_seconds: number;
  items_discovered: number;
  items_fetched: number;
  items_parsed: number;
  items_skipped_unchanged: number;
  items_deduplicated: number;
  items_failed: number;
  items_missing_upstream: number;
  bytes_downloaded: number;
  documents_path: string;
  errors: string[];
}

export interface DataSourceStats {
  source: string;
  documents_in_manifest: number;
  documents_by_type: Record<string, number>;
  total_runs_recorded: number;
  latest_report: IngestionReportSummary | null;
}

export interface ModelCapabilities {
  model_id: string;
  provider_name: string;
  deployment_type: string;
  context_window_tokens: number;
  max_output_tokens: number | null;
  supports_tool_calling: boolean;
  supports_structured_output: boolean;
  supports_streaming: boolean;
  input_price_per_1k_tokens: string | null;
  output_price_per_1k_tokens: string | null;
}

export interface RoutingPolicy {
  name: string;
  model_ids: string[];
}

export interface ModelsResponse {
  models: ModelCapabilities[];
  routes: RoutingPolicy[];
  tiers: Record<string, string>;
}

export interface MetricResult {
  metric_name: string;
  value: number;
  passed: boolean | null;
}

export interface EvaluationRow {
  id: string;
  run_id: string;
  task_id: string;
  scenario_id: string;
  policy_name: string;
  repetition: number;
  ablation_flags: string;
  metric_name: string;
  value: number;
  passed: boolean | null;
  recorded_at: string;
}

export interface BenchmarkRunReport {
  scenario_id: string;
  task_id: string | null;
  status: string;
  error?: string;
  metrics: MetricResult[];
}

export type WorkflowName = "docs-investigation" | "github-issue" | "incident" | "multi-source-qa";
export type BudgetPolicyName =
  | "none"
  | "fixed-cheap"
  | "fixed-expensive"
  | "fixed-even"
  | "heuristic"
  | "learned";

export interface AgentTaskCreate {
  goal?: string;
  workflow?: WorkflowName;
  question?: string;
  owner?: string;
  repo?: string;
  issue_number?: number;
  symptom?: string;
  scenario_id?: string;
  strategy?: AgentStrategy;
  model_id?: string;
  max_tokens_budget?: number;
  max_usd_budget?: number;
  max_seconds_budget?: number;
  max_steps?: number;
  max_replan_rounds?: number;
  budget_policy?: BudgetPolicyName;
}

// ---------------------------------------------------------------------------
// API calls, one per `/v1/*` route
// ---------------------------------------------------------------------------

/**
 * Subscribes to a task's live SSE event stream. Plain `EventSource` can't attach
 * the `Authorization` header this API requires, so this reads the stream manually
 * via `fetch` + a `ReadableStream` reader. Returns an unsubscribe function.
 */
export function subscribeToTaskEvents(
  taskId: string,
  onEvent: (event: ExecutionEvent) => void,
  onError: (message: string) => void,
): () => void {
  const controller = new AbortController();
  const token = getApiToken();

  (async () => {
    try {
      const response = await fetch(`${API_BASE_URL}/v1/agent-tasks/${taskId}/events/stream`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        signal: controller.signal,
      });
      if (!response.ok || !response.body) {
        onError(`stream request failed (${response.status})`);
        return;
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const chunks = buffer.split("\n\n");
        buffer = chunks.pop() ?? "";
        for (const chunk of chunks) {
          const line = chunk.split("\n").find((l) => l.startsWith("data: "));
          if (!line) continue;
          try {
            onEvent(JSON.parse(line.slice("data: ".length)) as ExecutionEvent);
          } catch {
            // malformed event — skip rather than crash the stream
          }
        }
      }
    } catch (err) {
      if (controller.signal.aborted) return;
      onError(err instanceof Error ? err.message : "stream connection failed");
    }
  })();

  return () => controller.abort();
}

export const api = {
  health: () => apiFetch<{ status: string; version: string; components: unknown[] }>("/health"),

  createAgentTask: (body: AgentTaskCreate) =>
    apiFetch<{ task_id: string }>("/v1/agent-tasks", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getAgentTask: (taskId: string) => apiFetch<AgentState>(`/v1/agent-tasks/${taskId}`),
  listAgentTaskEvents: (taskId: string) =>
    apiFetch<ExecutionEvent[]>(`/v1/agent-tasks/${taskId}/events`),
  cancelAgentTask: (taskId: string) =>
    apiFetch<AgentState>(`/v1/agent-tasks/${taskId}/cancel`, { method: "POST" }),
  approveAgentTaskStep: (taskId: string) =>
    apiFetch<AgentState>(`/v1/agent-tasks/${taskId}/approve`, { method: "POST" }),
  rejectAgentTaskStep: (taskId: string) =>
    apiFetch<AgentState>(`/v1/agent-tasks/${taskId}/reject`, { method: "POST" }),
  agentTaskEventsStreamUrl: (taskId: string) =>
    `${API_BASE_URL}/v1/agent-tasks/${taskId}/events/stream`,

  queryRetrieval: (query: string, k: number, strategy: RetrievalStrategyName) =>
    apiFetch<RetrievalResult[]>("/v1/retrieval/query", {
      method: "POST",
      body: JSON.stringify({ query, k, strategy }),
    }),

  listDataSources: () => apiFetch<DataSource[]>("/v1/data-sources"),
  getDataSourceStats: (name: string) =>
    apiFetch<DataSourceStats>(`/v1/data-sources/${encodeURIComponent(name)}/stats`),
  triggerIngest: (name: string) =>
    apiFetch<{ source: string; status: string }>(
      `/v1/data-sources/${encodeURIComponent(name)}/ingest`,
      { method: "POST" },
    ),

  listMemory: (params: {
    kind?: MemoryKind;
    task_id?: string;
    session_id?: string;
    tenant_id?: string;
    text?: string;
    k?: number;
  }) => {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== "") search.set(key, String(value));
    }
    const qs = search.toString();
    return apiFetch<MemoryRecord[]>(`/v1/memory${qs ? `?${qs}` : ""}`);
  },
  getMemoryRecord: (recordId: string) =>
    apiFetch<MemoryRecord>(`/v1/memory/${encodeURIComponent(recordId)}`),
  deleteMemoryRecord: (recordId: string) =>
    apiFetch<MemoryRecord>(`/v1/memory/${encodeURIComponent(recordId)}`, { method: "DELETE" }),

  listTools: () => apiFetch<ToolDefinition[]>("/v1/tools"),
  getTool: (name: string) => apiFetch<ToolDefinition>(`/v1/tools/${encodeURIComponent(name)}`),
  invokeTool: (name: string, args: Record<string, unknown>, approve: boolean) =>
    apiFetch<ToolInvokeResponse>(`/v1/tools/${encodeURIComponent(name)}/invoke`, {
      method: "POST",
      body: JSON.stringify({ arguments: args, approve }),
    }),

  runBenchmark: (scenarioId: string | null, modelId: string) =>
    apiFetch<BenchmarkRunReport[]>("/v1/benchmarks/run", {
      method: "POST",
      body: JSON.stringify({ scenario_id: scenarioId, model_id: modelId }),
    }),

  listEvaluations: () => apiFetch<EvaluationRow[]>("/v1/evaluations"),
  getEvaluationHistory: (scenarioId: string) =>
    apiFetch<EvaluationRow[]>(`/v1/evaluations/${encodeURIComponent(scenarioId)}`),

  listModels: () => apiFetch<ModelsResponse>("/v1/models"),
};
