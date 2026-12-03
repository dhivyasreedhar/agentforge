import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import MemoryPage from "@/app/memory/page";
import { ApiError, api, type MemoryRecord } from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, api: { listMemory: vi.fn(), deleteMemoryRecord: vi.fn() } };
});

const RECORD: MemoryRecord = {
  record_id: "m1",
  kind: "semantic",
  task_id: null,
  session_id: null,
  tenant_id: null,
  content: "checkout depends on payment",
  metadata: {},
  confidence: 0.9,
  source_refs: ["tool:search"],
  status: "active",
  version: 1,
  supersedes_record_id: null,
  created_at: new Date().toISOString(),
  updated_at: new Date().toISOString(),
  expires_at: null,
};

describe("MemoryPage", () => {
  beforeEach(() => vi.clearAllMocks());

  it("searches and renders real memory records", async () => {
    vi.mocked(api.listMemory).mockResolvedValue([RECORD]);
    const user = userEvent.setup();
    render(<MemoryPage />);
    await user.click(screen.getByRole("button", { name: /^search$/i }));
    expect(await screen.findByText(/checkout depends on payment/)).toBeInTheDocument();
  });

  it("shows an error state when the query fails", async () => {
    vi.mocked(api.listMemory).mockRejectedValue(new ApiError(500, "store unavailable"));
    const user = userEvent.setup();
    render(<MemoryPage />);
    await user.click(screen.getByRole("button", { name: /^search$/i }));
    expect(await screen.findByText("store unavailable")).toBeInTheDocument();
  });

  it("deletes a record and removes it from the list", async () => {
    vi.mocked(api.listMemory).mockResolvedValue([RECORD]);
    vi.mocked(api.deleteMemoryRecord).mockResolvedValue(RECORD);
    const user = userEvent.setup();
    render(<MemoryPage />);
    await user.click(screen.getByRole("button", { name: /^search$/i }));
    await screen.findByText(/checkout depends on payment/);
    await user.click(screen.getByRole("button", { name: /delete record m1/i }));
    await waitFor(() => expect(api.deleteMemoryRecord).toHaveBeenCalledWith("m1"));
    expect(screen.queryByText(/checkout depends on payment/)).not.toBeInTheDocument();
  });
});
