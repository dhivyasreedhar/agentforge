import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ToolsPage from "@/app/tools/page";
import { ApiError, api, type ToolDefinition } from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    api: { listTools: vi.fn(), invokeTool: vi.fn() },
  };
});

const TOOL: ToolDefinition = {
  name: "search_traces",
  description: "search Jaeger traces",
  source_kind: "python_function",
  input_schema: { type: "object", properties: {} },
  output_schema: null,
  permission: { level: "read_only", requires_approval: false, network_access: "allowlist", allowed_hosts: [] },
  idempotent: true,
  timeout_seconds: 15,
  max_retries: 2,
  tags: [],
};

describe("ToolsPage", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows an error state when the registry fails to load", async () => {
    vi.mocked(api.listTools).mockRejectedValue(new ApiError(500, "registry unavailable"));
    render(<ToolsPage />);
    expect(await screen.findByText("registry unavailable")).toBeInTheDocument();
  });

  it("lists real tools and invokes the selected one", async () => {
    vi.mocked(api.listTools).mockResolvedValue([TOOL]);
    vi.mocked(api.invokeTool).mockResolvedValue({
      result: { invocation_id: "i1", tool_name: "search_traces", ok: true, output: { count: 0 }, error: null, latency_seconds: 0.01, attempt: 1, idempotent_hit: false, resolved_refs: {} },
      traces: [],
    });
    const user = userEvent.setup();
    render(<ToolsPage />);

    await user.click(await screen.findByRole("button", { name: /search_traces/i }));
    expect(screen.getByText("search Jaeger traces")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^invoke$/i }));
    await waitFor(() => expect(api.invokeTool).toHaveBeenCalledWith("search_traces", {}, false));
    expect(await screen.findByText(/"ok": true/)).toBeInTheDocument();
  });
});
