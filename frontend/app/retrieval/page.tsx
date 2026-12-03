"use client";

import { useState } from "react";
import { api, type RetrievalResult, type RetrievalStrategyName } from "@/lib/api";
import { ErrorState, EmptyState } from "@/components/States";

const STRATEGIES: RetrievalStrategyName[] = [
  "dense",
  "sparse",
  "hybrid",
  "reranked",
  "query_decomposition",
  "multi_hop",
];

export default function RetrievalPage() {
  const [query, setQuery] = useState("");
  const [k, setK] = useState(5);
  const [results, setResults] = useState<Record<string, RetrievalResult[] | "error">>({});
  const [loading, setLoading] = useState(false);
  const [compareAll, setCompareAll] = useState(false);
  const [strategy, setStrategy] = useState<RetrievalStrategyName>("hybrid");

  async function run(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    const strategies = compareAll ? STRATEGIES : [strategy];
    const next: Record<string, RetrievalResult[] | "error"> = {};
    await Promise.all(
      strategies.map(async (s) => {
        try {
          next[s] = await api.queryRetrieval(query, k, s);
        } catch {
          next[s] = "error";
        }
      }),
    );
    setResults(next);
    setLoading(false);
  }

  return (
    <div className="stack">
      <h1>Retrieval debugging</h1>
      <form onSubmit={run} className="card stack">
        <div className="field">
          <label htmlFor="query">Query</label>
          <input id="query" value={query} onChange={(e) => setQuery(e.target.value)} required />
        </div>
        <div className="row">
          <div className="field" style={{ flex: 1 }}>
            <label htmlFor="k">Top K</label>
            <input
              id="k"
              type="number"
              value={k}
              onChange={(e) => setK(Number(e.target.value))}
              min={1}
            />
          </div>
          <div className="field" style={{ flex: 1 }}>
            <label htmlFor="strategy">Strategy</label>
            <select
              id="strategy"
              value={strategy}
              disabled={compareAll}
              onChange={(e) => setStrategy(e.target.value as RetrievalStrategyName)}
            >
              {STRATEGIES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>
          <div className="field" style={{ flex: 1 }}>
            <label htmlFor="compare-all" style={{ display: "inline" }}>
              <input
                id="compare-all"
                type="checkbox"
                style={{ width: "auto", display: "inline", marginRight: "0.4rem" }}
                checked={compareAll}
                onChange={(e) => setCompareAll(e.target.checked)}
              />
              Compare every strategy
            </label>
          </div>
        </div>
        <button type="submit" className="primary" disabled={loading || !query}>
          {loading ? "Querying…" : "Run"}
        </button>
      </form>

      {Object.entries(results).map(([s, res]) => (
        <section key={s} className="card">
          <h2>{s}</h2>
          {res === "error" ? (
            <ErrorState message="query failed for this strategy" />
          ) : res.length === 0 ? (
            <EmptyState message="No results." />
          ) : (
            <table>
              <thead>
                <tr>
                  <th scope="col">Rank</th>
                  <th scope="col">Content</th>
                  <th scope="col">Dense</th>
                  <th scope="col">Sparse</th>
                  <th scope="col">Fused</th>
                  <th scope="col">Rerank</th>
                </tr>
              </thead>
              <tbody>
                {res.map((r) => (
                  <tr key={r.chunk_id}>
                    <td>{r.retrieval_rank}</td>
                    <td>{r.content.slice(0, 160)}</td>
                    <td>{r.dense_score?.toFixed(3) ?? "—"}</td>
                    <td>{r.sparse_score?.toFixed(3) ?? "—"}</td>
                    <td>{r.fused_score?.toFixed(3) ?? "—"}</td>
                    <td>{r.rerank_score?.toFixed(3) ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      ))}
    </div>
  );
}
