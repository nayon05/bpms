import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { EligibilityOverview, EligibilityVersion } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { EligibilityCard } from "./EligibilityCard";

const v = (o: Partial<EligibilityVersion>): EligibilityVersion => ({
  id: 1, version_no: 1, statuses: ["APPROVED", "CORRECTED", "LOCKED"], effective_from: "2000-01-01T00:00:00Z", reason: "Approved baseline",
  created_by: null, created_at: "2026-01-01T00:00:00Z", state: "CURRENT", cancellable: false, ...o,
});
const overview = (versions: EligibilityVersion[]): EligibilityOverview => ({
  server_time: "2026-12-09T10:00:00+06:00", choices: ["SUBMITTED", "APPROVED", "CORRECTED", "LOCKED"], default: ["APPROVED", "CORRECTED", "LOCKED"],
  current: versions.find((x) => x.state === "CURRENT") as EligibilityVersion, versions,
});
const BASE = v({});
const SCHEDULED = v({ id: 2, version_no: 2, statuses: ["APPROVED", "LOCKED"], effective_from: "2026-12-20T02:00:00Z", reason: "Board decision", state: "SCHEDULED", cancellable: true });

function setup(create = vi.fn().mockResolvedValue(SCHEDULED), cancel = vi.fn().mockResolvedValue(undefined)) {
  const get = vi.fn().mockResolvedValue(overview([BASE, SCHEDULED]));
  renderWithProviders(<EligibilityCard />, { user: makeUser("SUPER_ADMIN"), api: fakeApi({ eligibility: { get, create, cancel } }) });
  return { get, create, cancel };
}
const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("EligibilityCard", () => {
  it("shows the policy in force, that DRAFT never counts, and the version history", async () => {
    setup();
    expect(await screen.findByText("APPROVED, CORRECTED, LOCKED", { selector: "strong" })).toBeInTheDocument();
    expect(screen.getByText(/Draft entries never count/)).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Eligibility policy versions" });
    expect(within(table).getByText("In force")).toBeInTheDocument();
    expect(within(table).getByText("APPROVED, LOCKED")).toBeInTheDocument();
    expect(within(table).getAllByRole("button", { name: /cancel change/i })).toHaveLength(1);
  });

  it("offers no DRAFT box and refuses an unchanged or empty set before sending", async () => {
    const { create } = setup();
    await userEvent.click(await screen.findByRole("button", { name: /schedule a change/i }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByLabelText("DRAFT")).toBeNull();
    fill("Takes effect (Asia/Dhaka)", "2026-12-10T08:00");
    fill("Reason", "board decision");
    await userEvent.click(within(dialog).getByRole("button", { name: "Schedule" }));
    expect(await within(dialog).findByText(/already the policy in force/)).toBeInTheDocument();
    for (const s of ["APPROVED", "CORRECTED", "LOCKED"]) await userEvent.click(within(dialog).getByLabelText(s));
    expect(await within(dialog).findByText(/at least one status/)).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });

  it("sends the statuses in workflow order, the Asia/Dhaka instant and the trimmed reason", async () => {
    const { create } = setup();
    await userEvent.click(await screen.findByRole("button", { name: /schedule a change/i }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByLabelText("CORRECTED"));
    await userEvent.click(within(dialog).getByLabelText("SUBMITTED"));
    fill("Takes effect (Asia/Dhaka)", "2026-12-10T08:00");
    fill("Reason", "  count pending entries too  ");
    await userEvent.click(within(dialog).getByRole("button", { name: "Schedule" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith({
      statuses: ["SUBMITTED", "APPROVED", "LOCKED"], effective_from: "2026-12-10T08:00:00+06:00", reason: "count pending entries too" }));
  });

  it("cancels a scheduled change after confirmation", async () => {
    const { cancel } = setup();
    await userEvent.click(await screen.findByRole("button", { name: /cancel change/i }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Version 2 \(APPROVED, LOCKED from/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel change" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith(2));
  });
});
