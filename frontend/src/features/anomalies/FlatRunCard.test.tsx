import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { FlatRunOverview, FlatRunVersion } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { FlatRunCard } from "./FlatRunCard";

const v = (o: Partial<FlatRunVersion>): FlatRunVersion => ({
  id: 1, version_no: 1, threshold_minutes: 1440, effective_from: "2000-01-01T00:00:00Z", reason: "Approved baseline", created_by: null,
  created_at: "2026-01-01T00:00:00Z", state: "CURRENT", cancellable: false, ...o,
});
const overview = (versions: FlatRunVersion[]): FlatRunOverview => ({
  server_time: "2026-12-09T10:00:00+06:00", minimum: 60, maximum: 10080, default: 1440,
  current: versions.find((x) => x.state === "CURRENT") as FlatRunVersion, versions,
});
const BASE = v({});
const SCHEDULED = v({ id: 2, version_no: 2, threshold_minutes: 720, effective_from: "2026-12-20T02:00:00Z", reason: "Ops agreed", state: "SCHEDULED", cancellable: true });

function setup(versions = [BASE, SCHEDULED], create = vi.fn().mockResolvedValue(SCHEDULED), cancel = vi.fn().mockResolvedValue(undefined)) {
  const get = vi.fn().mockResolvedValue(overview(versions));
  renderWithProviders(<FlatRunCard />, { user: makeUser("SUPER_ADMIN"), api: fakeApi({ anomalies: { flatRun: { get, create, cancel } } }) });
  return { get, create, cancel };
}

const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("FlatRunCard", () => {
  it("shows the threshold in force, the approved range, that it is global, and the version history", async () => {
    setup();
    expect(await screen.findByText("24 h", { selector: "strong" })).toBeInTheDocument();
    expect(screen.getByText(/range 1 h to 168 h/i)).toBeInTheDocument();
    expect(screen.getByText(/same for every PBS, feeder and measure/i)).toBeInTheDocument();
    expect(screen.getByText(/missing period ends a run/i)).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Flat-run threshold versions" });
    expect(within(table).getByText("In force")).toBeInTheDocument();
    expect(within(table).getByText("12 h (720 min)")).toBeInTheDocument();
    expect(within(table).getAllByRole("button", { name: /cancel change/i })).toHaveLength(1);   // only the scheduled one
  });

  it("refuses values outside 60 to 10080 minutes before sending anything and says why", async () => {
    const { create } = setup();
    await userEvent.click(await screen.findByRole("button", { name: /schedule a change/i }));
    for (const [text, message] of [["59", /at least 60/], ["10081", /at most 10080/]] as const) {
      fill("Threshold (minutes)", text);
      fill("Takes effect (Asia/Dhaka)", "2026-12-10T08:00");
      fill("Reason", "ops agreed");
      await userEvent.click(screen.getByRole("button", { name: "Schedule" }));
      expect(await screen.findByText(message)).toBeInTheDocument();
    }
    expect(create).not.toHaveBeenCalled();
  });

  it("sends exactly the threshold, the Asia/Dhaka instant and the trimmed reason", async () => {
    const { create } = setup();
    await userEvent.click(await screen.findByRole("button", { name: /schedule a change/i }));
    fill("Threshold (minutes)", " 360 ");
    fill("Takes effect (Asia/Dhaka)", "2026-12-10T08:00");
    fill("Reason", "  stuck meters seen sooner  ");
    await userEvent.click(screen.getByRole("button", { name: "Schedule" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith({ threshold_minutes: 360, effective_from: "2026-12-10T08:00:00+06:00", reason: "stuck meters seen sooner" }));
  });

  it("cancels a scheduled change after confirmation", async () => {
    const { cancel } = setup();
    await userEvent.click(await screen.findByRole("button", { name: /cancel change/i }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Version 2 \(12 h from/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel change" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith(2));
  });
});
