import type { AgentState } from "@/lib/api";

export function baseState(overrides: Partial<AgentState> = {}): AgentState {
  return {
    task_id: "t1",
    status: "running",
    plan: {
      plan_id: "p1",
      goal: "investigate checkout latency",
      steps: [
        {
          step_id: "s1",
          description: "search traces",
          kind: "tool_call",
          tool_name: "search_traces",
          tool_arguments: {},
          status: "done",
        },
      ],
      dependencies: [],
      version: 1,
    },
    budget: {
      total_tokens: 100000,
      total_usd: "2.00",
      total_seconds: 600,
      max_steps: 20,
      spent_tokens: 500,
      spent_usd: "0.01",
      spent_seconds: 3,
      spent_steps: 1,
    },
    strategy: "planner_executor_verifier",
    model_id: "llama3.2:3b",
    max_replan_rounds: 3,
    created_at: new Date().toISOString(),
    evidence: [],
    step_results: {},
    replan_rounds_used: 0,
    updated_at: new Date().toISOString(),
    ...overrides,
  };
}
