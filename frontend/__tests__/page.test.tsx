import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OverviewPage from "@/app/page";
import { api } from "@/lib/api";
import { addRecentTask } from "@/lib/recentTasks";

vi.mock("@/lib/api", () => ({
  api: {
    health: vi.fn(),
    getAgentTask: vi.fn(),
  },
  ApiError: class ApiError extends Error {},
}));

describe("OverviewPage", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.clearAllMocks();
  });

  it("shows a loading state before health resolves", () => {
    vi.mocked(api.health).mockReturnValue(new Promise(() => {}));
    render(<OverviewPage />);
    expect(screen.getByRole("status")).toHaveTextContent(/loading/i);
  });

  it("renders real health status once loaded", async () => {
    vi.mocked(api.health).mockResolvedValue({
      status: "ok",
      version: "0.1.0",
      components: [{ name: "postgres", status: "ok" }],
    });
    render(<OverviewPage />);
    await waitFor(() => expect(screen.getAllByText("ok").length).toBeGreaterThan(0));
    expect(screen.getByText(/v0.1.0/)).toBeInTheDocument();
  });

  it("shows an error state when health fails to load", async () => {
    vi.mocked(api.health).mockRejectedValue(new Error("network down"));
    render(<OverviewPage />);
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("network down"));
  });

  it("lists recent tasks created from this browser with live status", async () => {
    addRecentTask({ task_id: "t1", goal: "investigate checkout", created_at: new Date().toISOString() });
    vi.mocked(api.health).mockResolvedValue({ status: "ok", version: "0.1.0", components: [] });
    vi.mocked(api.getAgentTask).mockResolvedValue({ status: "running" } as never);
    render(<OverviewPage />);
    expect(await screen.findByText("investigate checkout")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("running")).toBeInTheDocument());
  });

  it("shows an empty state when no recent tasks exist", async () => {
    vi.mocked(api.health).mockResolvedValue({ status: "ok", version: "0.1.0", components: [] });
    render(<OverviewPage />);
    expect(await screen.findByText(/no tasks created/i)).toBeInTheDocument();
  });
});
