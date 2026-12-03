import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import DataSourcesPage from "@/app/data-sources/page";
import { ApiError, api } from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    api: { listDataSources: vi.fn(), getDataSourceStats: vi.fn(), triggerIngest: vi.fn() },
  };
});

describe("DataSourcesPage", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows an error state when sources fail to load", async () => {
    vi.mocked(api.listDataSources).mockRejectedValue(new ApiError(500, "config missing"));
    render(<DataSourcesPage />);
    expect(await screen.findByText("config missing")).toBeInTheDocument();
  });

  it("lists sources and shows real stats for the selected one", async () => {
    vi.mocked(api.listDataSources).mockResolvedValue([
      { name: "otel-io-concepts", connector_type: "web", license: "CC-BY", max_items: 50, description: "concepts" },
    ]);
    vi.mocked(api.getDataSourceStats).mockResolvedValue({
      source: "otel-io-concepts",
      documents_in_manifest: 12,
      documents_by_type: { markdown: 12 },
      total_runs_recorded: 1,
      latest_report: null,
    });
    const user = userEvent.setup();
    render(<DataSourcesPage />);

    await user.click(await screen.findByRole("button", { name: /otel-io-concepts/i }));
    expect(await screen.findByText("Documents in manifest: 12")).toBeInTheDocument();
  });

  it("triggers a real ingest run for the selected source", async () => {
    vi.mocked(api.listDataSources).mockResolvedValue([
      { name: "otel-io-concepts", connector_type: "web", license: "CC-BY", max_items: 50, description: "concepts" },
    ]);
    vi.mocked(api.getDataSourceStats).mockResolvedValue({
      source: "otel-io-concepts",
      documents_in_manifest: 0,
      documents_by_type: {},
      total_runs_recorded: 0,
      latest_report: null,
    });
    vi.mocked(api.triggerIngest).mockResolvedValue({ source: "otel-io-concepts", status: "started" });
    const user = userEvent.setup();
    render(<DataSourcesPage />);

    await user.click(await screen.findByRole("button", { name: /otel-io-concepts/i }));
    await user.click(await screen.findByRole("button", { name: /trigger ingest/i }));
    await waitFor(() => expect(api.triggerIngest).toHaveBeenCalledWith("otel-io-concepts"));
  });
});
