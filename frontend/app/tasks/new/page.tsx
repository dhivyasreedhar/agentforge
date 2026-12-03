"use client";

import Link from "next/link";
import { useId, useState } from "react";
import {
  api,
  ApiError,
  type AgentStrategy,
  type AgentTaskCreate,
  type BudgetPolicyName,
  type WorkflowName,
} from "@/lib/api";
import { addRecentTask } from "@/lib/recentTasks";

type ConfigForm = AgentTaskCreate & { key: string };

let nextKey = 1;

function defaultConfig(): ConfigForm {
  return {
    key: String(nextKey++),
    goal: "",
    strategy: "planner_executor_verifier",
    model_id: "llama3.2:3b",
    max_tokens_budget: 200_000,
    max_usd_budget: 2.0,
    max_seconds_budget: 600,
    max_steps: 20,
    max_replan_rounds: 3,
    budget_policy: "none",
  };
}

const STRATEGIES: AgentStrategy[] = ["planner_executor_verifier", "plan_and_execute", "react"];
const BUDGET_POLICIES: BudgetPolicyName[] = [
  "none",
  "fixed-cheap",
  "fixed-expensive",
  "fixed-even",
  "heuristic",
  "learned",
];
const WORKFLOWS: { value: WorkflowName | ""; label: string }[] = [
  { value: "", label: "Free-form goal" },
  { value: "incident", label: "Incident investigation" },
  { value: "docs-investigation", label: "Docs investigation" },
  { value: "github-issue", label: "GitHub issue investigation" },
  { value: "multi-source-qa", label: "Multi-source Q&A" },
];

export default function PlaygroundPage() {
  const [configs, setConfigs] = useState<ConfigForm[]>([defaultConfig()]);
  const [submitting, setSubmitting] = useState(false);
  const [created, setCreated] = useState<{ key: string; task_id: string; goal: string }[]>([]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const formId = useId();

  function updateConfig(key: string, patch: Partial<ConfigForm>) {
    setConfigs((prev) => prev.map((c) => (c.key === key ? { ...c, ...patch } : c)));
  }

  function addConfig() {
    setConfigs((prev) => [...prev, { ...defaultConfig(), goal: prev[0]?.goal ?? "" }]);
  }

  function removeConfig(key: string) {
    setConfigs((prev) => (prev.length > 1 ? prev.filter((c) => c.key !== key) : prev));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setErrors({});
    const results: { key: string; task_id: string; goal: string }[] = [];
    const newErrors: Record<string, string> = {};
    for (const config of configs) {
      const { key, ...body } = config;
      try {
        const { task_id } = await api.createAgentTask(body);
        const goal = body.goal || body.question || body.symptom || body.workflow || task_id;
        addRecentTask({ task_id, goal, created_at: new Date().toISOString() });
        results.push({ key, task_id, goal });
      } catch (err) {
        newErrors[key] = err instanceof ApiError ? err.message : "failed to create task";
      }
    }
    setCreated(results);
    setErrors(newErrors);
    setSubmitting(false);
  }

  return (
    <div className="stack">
      <h1>Agent playground</h1>
      <p className="muted">
        Launch one investigation, or add multiple configurations (strategy/model/budget policy)
        to compare them side by side on the same goal.
      </p>

      <form onSubmit={handleSubmit} className="stack" id={formId}>
        {configs.map((config, index) => (
          <fieldset key={config.key} className="card">
            <legend>Configuration {index + 1}</legend>

            <div className="field">
              <label htmlFor={`workflow-${config.key}`}>Workflow</label>
              <select
                id={`workflow-${config.key}`}
                value={config.workflow ?? ""}
                onChange={(e) =>
                  updateConfig(config.key, {
                    workflow: (e.target.value || undefined) as WorkflowName | undefined,
                  })
                }
              >
                {WORKFLOWS.map((w) => (
                  <option key={w.value} value={w.value}>
                    {w.label}
                  </option>
                ))}
              </select>
            </div>

            {!config.workflow && (
              <div className="field">
                <label htmlFor={`goal-${config.key}`}>Goal</label>
                <textarea
                  id={`goal-${config.key}`}
                  rows={2}
                  value={config.goal ?? ""}
                  onChange={(e) => updateConfig(config.key, { goal: e.target.value })}
                  required
                />
              </div>
            )}
            {config.workflow === "incident" && (
              <div className="field">
                <label htmlFor={`symptom-${config.key}`}>Symptom</label>
                <textarea
                  id={`symptom-${config.key}`}
                  rows={2}
                  value={config.symptom ?? ""}
                  onChange={(e) => updateConfig(config.key, { symptom: e.target.value })}
                  required
                />
              </div>
            )}
            {(config.workflow === "docs-investigation" || config.workflow === "multi-source-qa") && (
              <div className="field">
                <label htmlFor={`question-${config.key}`}>Question</label>
                <textarea
                  id={`question-${config.key}`}
                  rows={2}
                  value={config.question ?? ""}
                  onChange={(e) => updateConfig(config.key, { question: e.target.value })}
                  required
                />
              </div>
            )}
            {config.workflow === "github-issue" && (
              <div className="row">
                <div className="field" style={{ flex: 1 }}>
                  <label htmlFor={`owner-${config.key}`}>Owner</label>
                  <input
                    id={`owner-${config.key}`}
                    value={config.owner ?? ""}
                    onChange={(e) => updateConfig(config.key, { owner: e.target.value })}
                    required
                  />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label htmlFor={`repo-${config.key}`}>Repo</label>
                  <input
                    id={`repo-${config.key}`}
                    value={config.repo ?? ""}
                    onChange={(e) => updateConfig(config.key, { repo: e.target.value })}
                    required
                  />
                </div>
                <div className="field" style={{ width: 120 }}>
                  <label htmlFor={`issue-${config.key}`}>Issue #</label>
                  <input
                    id={`issue-${config.key}`}
                    type="number"
                    value={config.issue_number ?? ""}
                    onChange={(e) =>
                      updateConfig(config.key, { issue_number: Number(e.target.value) })
                    }
                    required
                  />
                </div>
              </div>
            )}

            <div className="row">
              <div className="field" style={{ flex: 1 }}>
                <label htmlFor={`strategy-${config.key}`}>Strategy</label>
                <select
                  id={`strategy-${config.key}`}
                  value={config.strategy}
                  onChange={(e) =>
                    updateConfig(config.key, { strategy: e.target.value as AgentStrategy })
                  }
                >
                  {STRATEGIES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field" style={{ flex: 1 }}>
                <label htmlFor={`model-${config.key}`}>Model ID</label>
                <input
                  id={`model-${config.key}`}
                  value={config.model_id}
                  onChange={(e) => updateConfig(config.key, { model_id: e.target.value })}
                />
              </div>
              <div className="field" style={{ flex: 1 }}>
                <label htmlFor={`policy-${config.key}`}>Budget policy</label>
                <select
                  id={`policy-${config.key}`}
                  value={config.budget_policy}
                  onChange={(e) =>
                    updateConfig(config.key, {
                      budget_policy: e.target.value as BudgetPolicyName,
                    })
                  }
                >
                  {BUDGET_POLICIES.map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="row">
              <div className="field" style={{ flex: 1 }}>
                <label htmlFor={`usd-${config.key}`}>Max USD</label>
                <input
                  id={`usd-${config.key}`}
                  type="number"
                  step="0.1"
                  value={config.max_usd_budget}
                  onChange={(e) =>
                    updateConfig(config.key, { max_usd_budget: Number(e.target.value) })
                  }
                />
              </div>
              <div className="field" style={{ flex: 1 }}>
                <label htmlFor={`steps-${config.key}`}>Max steps</label>
                <input
                  id={`steps-${config.key}`}
                  type="number"
                  value={config.max_steps}
                  onChange={(e) => updateConfig(config.key, { max_steps: Number(e.target.value) })}
                />
              </div>
              <div className="field" style={{ flex: 1 }}>
                <label htmlFor={`seconds-${config.key}`}>Max seconds</label>
                <input
                  id={`seconds-${config.key}`}
                  type="number"
                  value={config.max_seconds_budget}
                  onChange={(e) =>
                    updateConfig(config.key, { max_seconds_budget: Number(e.target.value) })
                  }
                />
              </div>
            </div>

            {configs.length > 1 && (
              <button type="button" onClick={() => removeConfig(config.key)}>
                Remove this configuration
              </button>
            )}
            {errors[config.key] && (
              <p role="alert" style={{ color: "var(--danger)" }}>
                {errors[config.key]}
              </p>
            )}
          </fieldset>
        ))}

        <div className="row">
          <button type="button" onClick={addConfig}>
            + Add another configuration to compare
          </button>
          <button type="submit" className="primary" disabled={submitting}>
            {submitting ? "Launching…" : configs.length > 1 ? "Launch all" : "Launch"}
          </button>
        </div>
      </form>

      {created.length > 0 && (
        <section className="card">
          <h2>Launched</h2>
          <ul>
            {created.map((c) => (
              <li key={c.key}>
                <Link href={`/tasks/${c.task_id}`}>{c.goal}</Link>{" "}
                <span className="muted">({c.task_id})</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
