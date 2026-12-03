import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ModelsPage from "@/app/models/page";
import { ApiError, api } from "@/lib/api";
import { baseState } from "./_fixtures";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, api: { listModels: vi.fn(), getAgentTask: vi.fn() } };
});

describe("ModelsPage", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows an error state when the registry fails to load", async () => {
    vi.mocked(api.listModels).mockRejectedValue(new ApiError(500, "registry unavailable"));
    render(<ModelsPage />);
    expect(await screen.findByText("registry unavailable")).toBeInTheDocument();
  });

  it("renders the real model/route/tier tables and looks up a task's real cost", async () => {
    vi.mocked(api.listModels).mockResolvedValue({
      models: [
        {
          model_id: "llama3.2:3b",
          provider_name: "ollama",
          deployment_type: "local",
          context_window_tokens: 128000,
          max_output_tokens: null,
          supports_tool_calling: true,
          supports_structured_output: true,
          supports_streaming: true,
          input_price_per_1k_tokens: null,
          output_price_per_1k_tokens: null,
        },
      ],
      routes: [{ name: "default", model_ids: ["llama3.2:3b"] }],
      tiers: { cheap: "llama3.2:3b" },
    });
    vi.mocked(api.getAgentTask).mockResolvedValue(baseState());
    const user = userEvent.setup();
    render(<ModelsPage />);

    expect((await screen.findAllByText("llama3.2:3b")).length).toBeGreaterThan(0);
    expect(screen.getByText("default")).toBeInTheDocument();
    expect(screen.getByText("cheap")).toBeInTheDocument();

    await user.type(screen.getByLabelText(/task id/i), "t1");
    await user.click(screen.getByRole("button", { name: /look up/i }));
    await waitFor(() => expect(api.getAgentTask).toHaveBeenCalledWith("t1"));
    expect(await screen.findByText(/Spent \$0.01 of \$2.00/)).toBeInTheDocument();
  });
});
