"use client";

import { useEffect, useState } from "react";
import { api, ApiError, type ToolDefinition, type ToolInvokeResponse } from "@/lib/api";
import { ErrorState, LoadingState, EmptyState } from "@/components/States";

export default function ToolsPage() {
  const [tools, setTools] = useState<ToolDefinition[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [argsText, setArgsText] = useState("{}");
  const [approve, setApprove] = useState(false);
  const [invokeError, setInvokeError] = useState<string | null>(null);
  const [invoking, setInvoking] = useState(false);
  const [result, setResult] = useState<ToolInvokeResponse | null>(null);

  function load() {
    setError(null);
    api
      .listTools()
      .then(setTools)
      .catch((e) => setError(e instanceof ApiError ? e.message : "failed to load tools"));
  }

  useEffect(load, []);

  const selectedTool = tools?.find((t) => t.name === selected) ?? null;

  async function invoke() {
    if (!selected) return;
    setInvoking(true);
    setInvokeError(null);
    setResult(null);
    let parsedArgs: Record<string, unknown>;
    try {
      parsedArgs = JSON.parse(argsText);
    } catch {
      setInvokeError("arguments must be valid JSON");
      setInvoking(false);
      return;
    }
    try {
      const response = await api.invokeTool(selected, parsedArgs, approve);
      setResult(response);
    } catch (err) {
      setInvokeError(err instanceof ApiError ? err.message : "invocation failed");
    } finally {
      setInvoking(false);
    }
  }

  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!tools) return <LoadingState label="Loading tools…" />;

  return (
    <div className="stack">
      <h1>Tool registry</h1>
      {tools.length === 0 ? (
        <EmptyState message="No tools registered." />
      ) : (
        <div className="row" style={{ alignItems: "flex-start" }}>
          <section className="card" style={{ flex: 1, minWidth: 260 }} aria-label="Tool list">
            <ul>
              {tools.map((t) => (
                <li key={t.name} style={{ marginBottom: "0.4rem" }}>
                  <button
                    onClick={() => {
                      setSelected(t.name);
                      setResult(null);
                      setInvokeError(null);
                    }}
                    aria-pressed={selected === t.name}
                    style={{
                      width: "100%",
                      textAlign: "left",
                      background: selected === t.name ? "var(--accent)" : "var(--surface)",
                      color: selected === t.name ? "var(--accent-contrast)" : "inherit",
                    }}
                  >
                    <strong>{t.name}</strong>
                    <div className="muted" style={{ fontSize: "0.8rem" }}>
                      {t.permission.level}
                      {t.permission.requires_approval ? " · requires approval" : ""}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          </section>

          <section className="card" style={{ flex: 2, minWidth: 320 }} aria-label="Tool detail">
            {!selectedTool ? (
              <EmptyState message="Select a tool to inspect it." />
            ) : (
              <div className="stack">
                <div>
                  <h2>{selectedTool.name}</h2>
                  <p>{selectedTool.description}</p>
                  <p className="muted">
                    source: {selectedTool.source_kind} · timeout: {selectedTool.timeout_seconds}s ·
                    retries: {selectedTool.max_retries}
                  </p>
                </div>
                <div>
                  <h3>Input schema</h3>
                  <pre>{JSON.stringify(selectedTool.input_schema, null, 2)}</pre>
                </div>
                <div>
                  <h3>Try it now</h3>
                  <div className="field">
                    <label htmlFor="tool-args">Arguments (JSON)</label>
                    <textarea
                      id="tool-args"
                      rows={5}
                      value={argsText}
                      onChange={(e) => setArgsText(e.target.value)}
                    />
                  </div>
                  {selectedTool.permission.requires_approval && (
                    <div className="field">
                      <label htmlFor="tool-approve" style={{ display: "inline" }}>
                        <input
                          id="tool-approve"
                          type="checkbox"
                          style={{ width: "auto", display: "inline", marginRight: "0.4rem" }}
                          checked={approve}
                          onChange={(e) => setApprove(e.target.checked)}
                        />
                        Pre-approve this write call
                      </label>
                    </div>
                  )}
                  <button className="primary" onClick={invoke} disabled={invoking}>
                    {invoking ? "Invoking…" : "Invoke"}
                  </button>
                  {invokeError && <ErrorState message={invokeError} />}
                  {result && (
                    <div className="stack" style={{ marginTop: "0.8rem" }}>
                      <h4>Result</h4>
                      <pre>{JSON.stringify(result.result, null, 2)}</pre>
                      <h4>Traces</h4>
                      <pre>{JSON.stringify(result.traces, null, 2)}</pre>
                    </div>
                  )}
                </div>
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
