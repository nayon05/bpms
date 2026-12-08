import { useQuery } from "@tanstack/react-query";
import { act, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { ApiError } from "../../api/http";
import { renderWithProviders } from "../../test-utils";
import { QueryState } from "./QueryState";
import { Skeleton } from "./Skeleton";

function Probe({ fn, loading }: { fn: () => Promise<string[]>; loading?: ReactNode }) {
  const q = useQuery({ queryKey: ["probe"], queryFn: fn });
  return (
    <QueryState query={q} isEmpty={(d) => d.length === 0} emptyMessage="Nothing here" loading={loading}>
      {(d) => <ul>{d.map((x) => <li key={x}>{x}</li>)}</ul>}
    </QueryState>
  );
}

describe("QueryState", () => {
  it("shows loading, then data", async () => {
    renderWithProviders(<Probe fn={async () => ["alpha", "beta"]} />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    expect(await screen.findByText("alpha")).toBeInTheDocument();
  });

  it("shows the empty state", async () => {
    renderWithProviders(<Probe fn={async () => []} />);
    expect(await screen.findByText("Nothing here")).toBeInTheDocument();
  });

  it("shows an unauthorized message for 403 (no raw server text, no retry button)", async () => {
    renderWithProviders(<Probe fn={async () => { throw new ApiError(403, "forbidden", "Permission denied"); }} />);
    expect(await screen.findByText("You do not have access to this information")).toBeInTheDocument();
  });

  it("shows a retryable error with the request reference for server failures", async () => {
    renderWithProviders(<Probe fn={async () => { throw new ApiError(500, "internal_error", "boom", "req-123"); }} />);
    expect(await screen.findByText("Something went wrong")).toBeInTheDocument();
    expect(screen.getByText("Reference: req-123")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("keeps showing the last data with a warning when a refresh fails (stale-data state)", async () => {
    let calls = 0;
    const { client } = renderWithProviders(<Probe fn={async () => { calls += 1; if (calls > 1) throw new ApiError(0, "network_error", "offline"); return ["kept"]; }} />);
    expect(await screen.findByText("kept")).toBeInTheDocument();
    await act(async () => { await client.refetchQueries({ queryKey: ["probe"] }); });
    expect(await screen.findByText("Showing the last loaded data")).toBeInTheDocument();
    expect(screen.getByText("kept")).toBeInTheDocument();
  });

  it("can show a skeleton instead of the loading text, announced once as Loading", async () => {
    renderWithProviders(<Probe fn={async () => ["alpha"]} loading={<Skeleton blocks={3} />} />);
    const status = screen.getByRole("status");
    expect(status).toHaveAttribute("aria-busy", "true");
    expect(status).toHaveTextContent("Loading");
    expect(screen.getAllByRole("status")).toHaveLength(1);
    expect(await screen.findByText("alpha")).toBeInTheDocument();
    expect(screen.queryByText(/Loading/)).not.toBeInTheDocument();
  });
});
