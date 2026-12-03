"use client";

import { useState } from "react";
import { api, ApiError, type MemoryKind, type MemoryRecord } from "@/lib/api";
import { ErrorState, EmptyState } from "@/components/States";

const KINDS: MemoryKind[] = ["working", "session", "episodic", "semantic", "procedural"];

export default function MemoryPage() {
  const [kind, setKind] = useState<MemoryKind | "">("");
  const [taskId, setTaskId] = useState("");
  const [sessionId, setSessionId] = useState("");
  const [text, setText] = useState("");
  const [records, setRecords] = useState<MemoryRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  async function search(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const results = await api.listMemory({
        kind: kind || undefined,
        task_id: taskId || undefined,
        session_id: sessionId || undefined,
        text: text || undefined,
        k: 25,
      });
      setRecords(results);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "failed to query memory");
    } finally {
      setLoading(false);
    }
  }

  async function remove(recordId: string) {
    setDeleteError(null);
    try {
      await api.deleteMemoryRecord(recordId);
      setRecords((prev) => prev?.filter((r) => r.record_id !== recordId) ?? null);
    } catch (err) {
      setDeleteError(err instanceof ApiError ? err.message : "failed to delete record");
    }
  }

  return (
    <div className="stack">
      <h1>Memory explorer</h1>
      <form onSubmit={search} className="card row" style={{ alignItems: "flex-end" }}>
        <div className="field" style={{ flex: 1 }}>
          <label htmlFor="kind">Kind</label>
          <select id="kind" value={kind} onChange={(e) => setKind(e.target.value as MemoryKind | "")}>
            <option value="">any</option>
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
        </div>
        <div className="field" style={{ flex: 1 }}>
          <label htmlFor="task-id">Task ID</label>
          <input id="task-id" value={taskId} onChange={(e) => setTaskId(e.target.value)} />
        </div>
        <div className="field" style={{ flex: 1 }}>
          <label htmlFor="session-id">Session ID</label>
          <input id="session-id" value={sessionId} onChange={(e) => setSessionId(e.target.value)} />
        </div>
        <div className="field" style={{ flex: 2 }}>
          <label htmlFor="text">Text (similarity)</label>
          <input id="text" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <button type="submit" className="primary" disabled={loading}>
          {loading ? "Searching…" : "Search"}
        </button>
      </form>

      {error && <ErrorState message={error} />}
      {deleteError && <ErrorState message={deleteError} />}

      {records && (
        <section className="card">
          {records.length === 0 ? (
            <EmptyState message="No memory records match this query." />
          ) : (
            <table>
              <thead>
                <tr>
                  <th scope="col">Kind</th>
                  <th scope="col">Content</th>
                  <th scope="col">Confidence</th>
                  <th scope="col">Status</th>
                  <th scope="col">Updated</th>
                  <th scope="col" aria-label="Actions" />
                </tr>
              </thead>
              <tbody>
                {records.map((r) => (
                  <tr key={r.record_id}>
                    <td>{r.kind}</td>
                    <td>{r.content.slice(0, 140)}</td>
                    <td>{r.confidence.toFixed(2)}</td>
                    <td>{r.status}</td>
                    <td className="muted">{new Date(r.updated_at).toLocaleString()}</td>
                    <td>
                      <button onClick={() => remove(r.record_id)} aria-label={`Delete record ${r.record_id}`}>
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}
    </div>
  );
}
