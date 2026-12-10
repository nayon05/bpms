import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Feeder } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { ImportDialog } from "./ImportDialog";

const feeders: Feeder[] = [
  { id: 1, grid_id: 1, code: "F1", name: "Feeder 1", is_active: true },
  { id: 2, grid_id: 2, code: "F1", name: "Feeder 1 (other grid)", is_active: true },
];
const gridCodes = new Map([[1, "G1"], [2, "G2"]]);
const HEADER = "feeder_code,date,hour,received_from_grid_mw,demand_mw";

function setup(opts: { bulk?: ReturnType<typeof vi.fn> } = {}) {
  const bulk = opts.bulk ?? vi.fn().mockResolvedValue({
    results: [{ index: 0, outcome: "created", entry_id: 9, error: null }],
    created: 1, updated: 0, unchanged: 0, rejected: 0,
  });
  const api = fakeApi({ entries: { bulk } });
  const onClose = vi.fn();
  renderWithProviders(
    <ImportDialog
      open onClose={onClose} feeders={feeders} gridCodes={gridCodes} chunkSize={200}
    />,
    { user: makeUser("PBS_OPERATOR"), api },
  );
  return { bulk, onClose };
}

async function choose(text: string): Promise<void> {
  const file = new File([text], "entries.csv", { type: "text/csv" });
  await userEvent.upload(screen.getByLabelText("CSV file"), file);
}

describe("ImportDialog", () => {
  it("enables Import only for a valid file, then sends the parsed items", async () => {
    const { bulk } = setup();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
    await choose(`${HEADER}\nG1/F1,2020-01-02,5,12.5,\n`);
    expect(await screen.findByText(/1 row\(s\) ready to import/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    await waitFor(() => expect(bulk).toHaveBeenCalledTimes(1));
    expect(bulk).toHaveBeenCalledWith([
      { feeder_id: 1, entry_date: "2020-01-02", entry_hour: 5, received_from_grid_mw: "12.5" },
    ], undefined);                                                      // no late reason typed: none is sent
    expect(
      await screen.findByText(/1 created, 0 updated, 0 unchanged, 0 rejected/),
    ).toBeInTheDocument();
  });

  it("shows every problem with its line and sends nothing", async () => {
    const { bulk } = setup();
    await choose(`${HEADER}\nF1,2020-01-02,5,1,\nG1/F1,2020-01-02,25,1,\n`);
    expect(await screen.findByText(/2 problem\(s\) in entries.csv/)).toBeInTheDocument();
    expect(screen.getByText(/Line 2: .*ambiguous/)).toBeInTheDocument();
    expect(screen.getByText(/Line 3: Invalid hour/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
    expect(bulk).not.toHaveBeenCalled();
  });

  it("refuses demand values: demand is calculated by the server (DEM-1)", async () => {
    const { bulk } = setup();
    expect(screen.getByText(/Demand is calculated by the server from the other values/)).toBeInTheDocument();
    await choose(`${HEADER}\nG1/F1,2020-01-02,5,1,9\n`);
    expect(await screen.findByText(/Demand is calculated by the server \(local generation/)).toBeInTheDocument();
    expect(bulk).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
  });

  it("lists rows the server rejected, by feeder, date and hour", async () => {
    const bulk = vi.fn().mockResolvedValue({
      results: [{
        index: 0, outcome: "rejected", entry_id: null,
        error: { code: "x", message: "Entry is locked" },
      }],
      created: 0, updated: 0, unchanged: 0, rejected: 1,
    });
    setup({ bulk });
    await choose(`${HEADER}\nG2/F1,2020-01-02,5,3,\n`);
    await userEvent.click(await screen.findByRole("button", { name: "Import" }));
    expect(
      await screen.findByText(/G2 \/ F1, 2020-01-02 .*: Entry is locked/),
    ).toBeInTheDocument();
    expect(screen.getByText(/1 rejected/)).toBeInTheDocument();
  });

  it("reports a server failure without losing the file preview", async () => {
    const bulk = vi.fn().mockRejectedValue(new Error("boom"));
    setup({ bulk });
    await choose(`${HEADER}\nG1/F1,2020-01-02,5,1,\n`);
    await userEvent.click(await screen.findByRole("button", { name: "Import" }));
    await waitFor(() => expect(bulk).toHaveBeenCalled());
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import" })).toBeEnabled();
  });

  it("sends the optional late reason, trimmed, with every batch", async () => {
    const { bulk } = setup();
    await userEvent.type(screen.getByLabelText(/reason for late rows/i), "  meter link was down  ");
    await choose(`${HEADER}\nG1/F1,2020-01-02,5,12.5,\n`);
    await userEvent.click(await screen.findByRole("button", { name: "Import" }));
    await waitFor(() => expect(bulk).toHaveBeenCalledTimes(1));
    expect(bulk.mock.calls[0]?.[1]).toBe("meter link was down");
  });

  it("blocks the import when the late reason is too long", async () => {
    const { bulk } = setup();
    fireEvent.change(screen.getByLabelText(/reason for late rows/i), { target: { value: "x".repeat(201) } });
    await choose(`${HEADER}\nG1/F1,2020-01-02,5,12.5,\n`);
    expect(await screen.findByText(/reason is too long/i)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Import" })).toBeDisabled();
    expect(bulk).not.toHaveBeenCalled();
  });

  it("blocks the import when a late reason is given but is shorter than 10 characters", async () => {
    const { bulk } = setup();
    fireEvent.change(screen.getByLabelText(/reason for late rows/i), { target: { value: "too short" } });
    await choose(`${HEADER}\nG1/F1,2020-01-02,5,12.5,\n`);
    expect(await screen.findByText(/reason is too short/i)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Import" })).toBeDisabled();
    expect(bulk).not.toHaveBeenCalled();
  });
});
