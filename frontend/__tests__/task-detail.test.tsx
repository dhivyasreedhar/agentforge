import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TaskDetailClient } from "@/app/tasks/[taskId]/TaskDetailClient";
import { ApiError, api } from "@/lib/api";
import { baseState } from "./_fixtures";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    api: {
      getAgentTask: vi.fn(),
      listAgentTaskEvents: vi.fn(),
      approveAgentTaskStep: vi.fn(),
      rejectAgentTaskStep: vi.fn(),
      cancelAgentTask: vi.fn(),
    },
    subscribeToTaskEvents: vi.fn(() => () => {}),
  };
});

describe("TaskDetailClient", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listAgentTaskEvents).mockResolvedValue([]);
  });

  it("shows a loading state before the task loads", () => {
    vi.mocked(api.getAgentTask).mockReturnValue(new Promise(() => {}));
    render(<TaskDetailClient taskId="t1" />);
    expect(screen.getByText(/loading task/i)).toBeInTheDocument();
  });

  it("renders the goal, status, and execution graph once loaded", async () => {
    vi.mocked(api.getAgentTask).mockResolvedValue(baseState());
    render(<TaskDetailClient taskId="t1" />);
    expect(await screen.findByText("investigate checkout latency")).toBeInTheDocument();
    expect(screen.getByText("running")).toBeInTheDocument();
  });

  it("shows an error state when loading fails", async () => {
    vi.mocked(api.getAgentTask).mockRejectedValue(new ApiError(404, "not found"));
    render(<TaskDetailClient taskId="missing" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("not found");
  });

  it("shows approve/reject controls for a pending step and approves it", async () => {
    const pendingState = baseState({
      status: "awaiting_approval",
      plan: {
        plan_id: "p1",
        goal: "investigate checkout latency",
        steps: [
          {
            step_id: "s2",
            description: "file a github issue",
            kind: "tool_call",
            tool_name: "github_issue_create",
            tool_arguments: { title: "bug" },
            status: "awaiting_approval",
          },
        ],
        dependencies: [],
        version: 1,
      },
    });
    vi.mocked(api.getAgentTask).mockResolvedValue(pendingState);
    vi.mocked(api.approveAgentTaskStep).mockResolvedValue(baseState({ status: "running" }));

    const user = userEvent.setup();
    render(<TaskDetailClient taskId="t1" />);

    expect(await screen.findByText(/approval required/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /approve/i }));
    await waitFor(() => expect(api.approveAgentTaskStep).toHaveBeenCalledWith("t1"));
  });

  it("renders the incident report once generate_incident_report has run", async () => {
    const state = baseState({
      status: "done",
      plan: {
        plan_id: "p1",
        goal: "investigate checkout latency",
        steps: [
          {
            step_id: "s3",
            description: "generate report",
            kind: "tool_call",
            tool_name: "generate_incident_report",
            tool_arguments: {},
            status: "done",
          },
        ],
        dependencies: [],
        version: 1,
      },
      step_results: {
        s3: {
          symptoms: ["checkout latency spike"],
          affected_services: ["checkoutservice"],
          observations: ["p99 latency rose 5x"],
          alternative_explanations: [],
          confidence: 0.8,
          recommended_remediation: "scale checkoutservice",
          scenario_id: null,
        },
      },
    });
    vi.mocked(api.getAgentTask).mockResolvedValue(state);
    render(<TaskDetailClient taskId="t1" />);
    expect(await screen.findByText(/scale checkoutservice/)).toBeInTheDocument();
    expect(screen.getByText("checkoutservice")).toBeInTheDocument();
  });
});
