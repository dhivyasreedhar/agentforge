"use client";

import { useEffect, useState } from "react";
import { api, ApiError, type DataSource, type DataSourceStats } from "@/lib/api";
import { ErrorState, LoadingState, EmptyState } from "@/components/States";

export default function DataSourcesPage() {
  const [sources, setSources] = useState<DataSource[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [stats, setStats] = useState<DataSourceStats | null>(null);
  const [statsError, setStatsError] = useState<string | null>(null);
  const [ingestMessage, setIngestMessage] = useState<string | null>(null);

  function load() {
    setError(null);
    api
      .listDataSources()
      .then(setSources)
      .catch((e) => setError(e instanceof ApiError ? e.message : "failed to load data sources"));
  }

  useEffect(load, []);

  function selectSource(name: string) {
    setSelected(name);
    setStats(null);
    setStatsError(null);
    api
      .getDataSourceStats(name)
      .then(setStats)
      .catch((e) => setStatsError(e instanceof ApiError ? e.message : "failed to load stats"));
  }

  async function ingest(name: string) {
    setIngestMessage(null);
    try {
      const res = await api.triggerIngest(name);
      setIngestMessage(`Ingestion ${res.status} for ${res.source}.`);
    } catch (err) {
      setIngestMessage(err instanceof ApiError ? err.message : "failed to trigger ingest");
    }
  }

  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!sources) return <LoadingState label="Loading data sources…" />;

  return (
    <div className="stack">
      <h1>Knowledge base explorer</h1>
      {sources.length === 0 ? (
        <EmptyState message="No ingestion sources configured." />
      ) : (
        <div className="row" style={{ alignItems: "flex-start" }}>
          <section className="card" style={{ flex: 1, minWidth: 260 }}>
            <ul>
              {sources.map((s) => (
                <li key={s.name} style={{ marginBottom: "0.5rem" }}>
                  <button
                    onClick={() => selectSource(s.name)}
                    aria-pressed={selected === s.name}
                    style={{
                      width: "100%",
                      textAlign: "left",
                      background: selected === s.name ? "var(--accent)" : "var(--surface)",
                      color: selected === s.name ? "var(--accent-contrast)" : "inherit",
                    }}
                  >
                    <strong>{s.name}</strong>
                    <div className="muted" style={{ fontSize: "0.8rem" }}>
                      {s.connector_type} · {s.license}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          </section>

          <section className="card" style={{ flex: 2, minWidth: 320 }}>
            {!selected ? (
              <EmptyState message="Select a source to view its ingestion stats." />
            ) : statsError ? (
              <ErrorState message={statsError} />
            ) : !stats ? (
              <LoadingState />
            ) : (
              <div className="stack">
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <h2>{stats.source}</h2>
                  <button onClick={() => ingest(stats.source)}>Trigger ingest</button>
                </div>
                {ingestMessage && <p className="muted">{ingestMessage}</p>}
                <p>Documents in manifest: {stats.documents_in_manifest}</p>
                <p>Total runs recorded: {stats.total_runs_recorded}</p>
                <div>
                  <h3>Documents by type</h3>
                  {Object.keys(stats.documents_by_type).length === 0 ? (
                    <EmptyState message="No documents ingested yet." />
                  ) : (
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">Type</th>
                          <th scope="col">Count</th>
                        </tr>
                      </thead>
                      <tbody>
                        {Object.entries(stats.documents_by_type).map(([type, count]) => (
                          <tr key={type}>
                            <td>{type}</td>
                            <td>{count}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
                <div>
                  <h3>Latest run</h3>
                  {stats.latest_report ? (
                    <pre>{JSON.stringify(stats.latest_report, null, 2)}</pre>
                  ) : (
                    <EmptyState message="No ingestion run recorded yet." />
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
