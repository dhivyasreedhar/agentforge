import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PlaygroundPage from "@/app/tasks/new/page";
import { api, ApiError } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: { createAgentTask: vi.fn() },
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
}));

describe("PlaygroundPage", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.clearAllMocks();
  });

  it("creates a task from a free-form goal and shows the launched link", async () => {
    vi.mocked(api.createAgentTask).mockResolvedValue({ task_id: "task-123" });
    const user = userEvent.setup();
    render(<PlaygroundPage />);

    await user.type(screen.getByLabelText(/goal/i), "investigate checkout latency");
    await user.click(screen.getByRole("button", { name: /launch$/i }));

    await waitFor(() =>
      expect(screen.getByRole("link", { name: /investigate checkout latency/ })).toBeInTheDocument(),
    );
    expect(api.createAgentTask).toHaveBeenCalledWith(
      expect.objectContaining({ goal: "investigate checkout latency" }),
    );
  });

  it("shows an error message per configuration when creation fails", async () => {
    vi.mocked(api.createAgentTask).mockRejectedValue(new ApiError(400, "budget_policy invalid"));
    const user = userEvent.setup();
    render(<PlaygroundPage />);

    await user.type(screen.getByLabelText(/goal/i), "test goal");
    await user.click(screen.getByRole("button", { name: /launch$/i }));

    expect(await screen.findByText("budget_policy invalid")).toBeInTheDocument();
  });

  it("supports adding a second configuration to compare", async () => {
    const user = userEvent.setup();
    render(<PlaygroundPage />);
    await user.click(screen.getByRole("button", { name: /add another configuration/i }));
    expect(screen.getByText("Configuration 2")).toBeInTheDocument();
  });
});
