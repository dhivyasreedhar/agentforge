/** Client-side only "recent tasks" list — there is no `GET /v1/agent-tasks` (list
 * all) route on the backend, so the Overview page tracks what this browser itself
 * has created, in localStorage, rather than inventing a backend feature.
 */

export interface RecentTask {
  task_id: string;
  goal: string;
  created_at: string;
}

const KEY = "agentforge.recent_tasks";
const MAX_ENTRIES = 25;

export function getRecentTasks(): RecentTask[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as RecentTask[]) : [];
  } catch {
    return [];
  }
}

export function addRecentTask(task: RecentTask): void {
  if (typeof window === "undefined") return;
  const existing = getRecentTasks().filter((t) => t.task_id !== task.task_id);
  const updated = [task, ...existing].slice(0, MAX_ENTRIES);
  window.localStorage.setItem(KEY, JSON.stringify(updated));
}
