import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import RetrievalPage from "@/app/retrieval/page";
import { api } from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, api: { queryRetrieval: vi.fn() } };
});

describe("RetrievalPage", () => {
  beforeEach(() => vi.clearAllMocks());

  it("runs a query against the selected strategy and shows real scores", async () => {
    vi.mocked(api.queryRetrieval).mockResolvedValue([
      {
        chunk_id: "c1",
        document_id: "d1",
        content: "checkout depends on payment",
        source_location: "otel-io-concepts",
        source_revision: null,
        document_type: "markdown",
        heading_context: [],
        dense_score: 0.91,
        sparse_score: null,
        fused_score: null,
        rerank_score: null,
        retrieval_rank: 0,
        strategy: "dense",
        hop: 0,
      },
    ]);
    const user = userEvent.setup();
    render(<RetrievalPage />);

    await user.type(screen.getByLabelText(/query/i), "how does checkout work");
    await user.click(screen.getByRole("button", { name: /^run$/i }));

    await waitFor(() => expect(api.queryRetrieval).toHaveBeenCalledWith("how does checkout work", 5, "hybrid"));
    expect(await screen.findByText(/checkout depends on payment/)).toBeInTheDocument();
    expect(screen.getByText("0.910")).toBeInTheDocument();
  });

  it("shows an empty state when a strategy returns no results", async () => {
    vi.mocked(api.queryRetrieval).mockResolvedValue([]);
    const user = userEvent.setup();
    render(<RetrievalPage />);
    await user.type(screen.getByLabelText(/query/i), "nothing matches this");
    await user.click(screen.getByRole("button", { name: /^run$/i }));
    expect(await screen.findByText(/no results/i)).toBeInTheDocument();
  });
});
