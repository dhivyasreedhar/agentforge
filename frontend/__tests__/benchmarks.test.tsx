import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import BenchmarksPage from "@/app/benchmarks/page";
import { ApiError, api } from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, api: { runBenchmark: vi.fn(), listEvaluations: vi.fn() } };
});

describe("BenchmarksPage", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows an empty state when there is no evaluation history yet", async () => {
    vi.mocked(api.listEvaluations).mockResolvedValue([]);
    render(<BenchmarksPage />);
    expect(await screen.findByText(/no evaluation history/i)).toBeInTheDocument();
  });

  it("shows an error state when evaluation history fails to load", async () => {
    vi.mocked(api.listEvaluations).mockRejectedValue(new ApiError(500, "db unavailable"));
    render(<BenchmarksPage />);
    expect(await screen.findByText("db unavailable")).toBeInTheDocument();
  });

  it("runs a benchmark and renders its real scored metrics", async () => {
    vi.mocked(api.listEvaluations).mockResolvedValue([]);
    vi.mocked(api.runBenchmark).mockResolvedValue([
      {
        scenario_id: "checkout-latency",
        task_id: "t1",
        status: "done",
        metrics: [{ metric_name: "affected_service_match", value: 1, passed: true }],
      },
    ]);
    const user = userEvent.setup();
    render(<BenchmarksPage />);
    await screen.findByText(/no evaluation history/i);

    await user.type(screen.getByLabelText(/scenario id/i), "checkout-latency");
    await user.click(screen.getByRole("button", { name: /^run$/i }));

    await waitFor(() => expect(api.runBenchmark).toHaveBeenCalledWith("checkout-latency", "llama3.2:3b"));
    expect(await screen.findByText("affected_service_match")).toBeInTheDocument();
  });
});
