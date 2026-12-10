import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { DataQualityResponse, Page, Pbs, TargetDefinition } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { TargetsPage } from "./TargetsPage";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 25, offset: 0 });
const target = (over: Partial<TargetDefinition>): TargetDefinition => ({
  id: 1, name: "pbs-demand", version: 1, description: "Operator-entered demand per feeder", source_semantics: "OPERATOR_ENTERED",
  spec: { type: "COLUMN", column: "received_from_grid_mw" }, feeder_aggregation: "SUM", eligible_statuses: ["APPROVED"], hour_convention: null,
  timezone: "Asia/Dhaka", status: "DRAFT", created_by: 1, approved_by: null, approved_at: null, approval_note: null, retired_at: null,
  created_at: "2026-10-01T00:00:00Z", updated_at: "2026-10-01T00:00:00Z", ...over,
});
const draft = target({ id: 1, version: 1 });
const approved = target({ id: 2, version: 2, status: "APPROVED", hour_convention: "HOUR_ENDING", approved_by: 2, approved_at: "2026-10-10T00:00:00Z", approval_note: "ref" });
const pbsRow = { id: 5, zone_id: 1, code: "P5", name: "Pbs Five" } as unknown as Pbs;

const quality = (t: TargetDefinition, official: boolean): DataQualityResponse => ({
  target: { id: t.id, name: t.name, version: t.version, status: t.status }, official, experimental: !official,
  hour_convention_used: t.hour_convention ?? "HOUR_BEGINNING", hour_convention_source: t.hour_convention ? "target" : "request_override",
  as_of: "2026-10-27T00:00:00Z", date_from: "2026-07-29", date_to: "2026-10-26", partial_policy: "drop", dataset_hash: "abcdef0123456789", rows: 2160,
  entries_considered: 4000, warnings: ["Feeder values are aggregated per the definition."],
  pbs: [{ pbs_id: 5, slots: 2160, usable_hours: 2000, completeness_pct: 92.6, status_counts: { COMPLETE: 2000, MISSING: 160 }, longest_gap_hours: 12,
    zero_values: 0, negative_values: 0, flat_runs_ge_24h: 0, value_min: 1, value_mean: 3, value_max: 6, coverage_change_dates: [],
    history: { span_days: 90, less_than_one_year: true, note: "Less than one full year: annual seasonality cannot be learned or validated." } }],
});

function setup(items: TargetDefinition[], extra: Record<string, unknown> = {}, role: Parameters<typeof makeUser>[0] = "SUPER_ADMIN", route = "/") {
  const targets = {
    list: vi.fn().mockResolvedValue(page(items)), create: vi.fn(), update: vi.fn(), approve: vi.fn(), retire: vi.fn(), remove: vi.fn(),
    ...(extra["targets"] as object | undefined),
  };
  const dataQuality = (extra["dataQuality"] as ReturnType<typeof vi.fn> | undefined) ?? vi.fn();
  const api = fakeApi({ forecasting: { targets, dataQuality }, pbs: { list: vi.fn().mockResolvedValue(page([pbsRow])) } });
  renderWithProviders(<TargetsPage />, { user: makeUser(role), api, route });
  return { targets, dataQuality };
}

describe("TargetsPage: definitions", () => {
  it("read-only users see definitions but no actions", async () => {
    setup([draft, approved], {}, "PBS_REPORT_VIEWER");
    expect(await screen.findByText("pbs-demand v1")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /new definition/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(edit|approve|retire|delete|new version)/i })).not.toBeInTheDocument();
  });

  it("offers the right actions per status", async () => {
    setup([draft, approved]);
    await screen.findByText("pbs-demand v1");
    for (const n of ["Edit pbs-demand v1", "Approve pbs-demand v1", "Delete pbs-demand v1", "Retire pbs-demand v2", "New version of pbs-demand v2"]) {
      expect(screen.getByRole("button", { name: n }), n).toBeInTheDocument();
    }
    expect(screen.queryByRole("button", { name: "Edit pbs-demand v2" })).not.toBeInTheDocument();      // approved is immutable
    expect(screen.queryByRole("button", { name: "Approve pbs-demand v2" })).not.toBeInTheDocument();
    expect(screen.getByText("Not decided")).toBeInTheDocument();                                          // the draft has no hour convention
  });

  it("approve: nothing is preselected, empty input is refused, and nothing is sent", async () => {
    const { targets } = setup([draft]);
    await userEvent.click(await screen.findByRole("button", { name: "Approve pbs-demand v1" }));
    const dialog = screen.getByRole("dialog", { name: "Approve pbs-demand v1" });
    for (const r of within(dialog).getAllByRole("radio")) expect(r).not.toBeChecked();
    expect(within(dialog).getByText(/approval is permanent/i)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve permanently" }));
    expect(await within(dialog).findByText("Required")).toBeInTheDocument();
    expect(within(dialog).getByText("Choose the hour convention")).toBeInTheDocument();
    expect(targets.approve).not.toHaveBeenCalled();
  });

  it("approve: sends the trimmed sign-off note and the explicit hour convention", async () => {
    const approve = vi.fn().mockResolvedValue({ ...draft, status: "APPROVED" });
    setup([draft], { targets: { approve } });
    await userEvent.click(await screen.findByRole("button", { name: "Approve pbs-demand v1" }));
    const dialog = screen.getByRole("dialog", { name: "Approve pbs-demand v1" });
    await userEvent.type(within(dialog).getByLabelText(/sign-off reference/i), "  Minutes of 2026-10-20 meeting  ");
    expect(within(dialog).queryByRole("radio", { name: /hour ending/i })).toBeNull();   // U-1/U-2: entry hours are hour-beginning
    await userEvent.click(within(dialog).getByRole("radio", { name: /hour beginning/i }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve permanently" }));
    expect(approve).toHaveBeenCalledWith(1, { approval_note: "Minutes of 2026-10-20 meeting", hour_convention: "HOUR_BEGINNING" });
  });

  it("approve: shows the server's own wording for a policy refusal", async () => {
    const approve = vi.fn().mockRejectedValue(new ApiError(403, "forbidden", "The approver must be a different user from the creator of the definition"));
    setup([draft], { targets: { approve } });
    await userEvent.click(await screen.findByRole("button", { name: "Approve pbs-demand v1" }));
    const dialog = screen.getByRole("dialog", { name: "Approve pbs-demand v1" });
    await userEvent.type(within(dialog).getByLabelText(/sign-off reference/i), "Minutes of 2026-10-20 meeting");
    await userEvent.click(within(dialog).getByRole("radio", { name: /hour beginning/i }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve permanently" }));
    expect(await within(dialog).findByText(/different user from the creator/i)).toBeInTheDocument();
    expect(dialog).toHaveAttribute("open");
  });

  it("new definition: business choices start blank and are required", async () => {
    const { targets } = setup([]);
    await userEvent.click(await screen.findByRole("button", { name: /new definition/i }));
    const dialog = screen.getByRole("dialog", { name: "New target definition" });
    expect(within(dialog).getByLabelText(/how is demand obtained/i)).toHaveValue("");
    expect(within(dialog).getByLabelText(/how are feeder values combined/i)).toHaveValue("");
    for (const box of within(dialog).getAllByRole("checkbox")) expect(box).not.toBeChecked();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save draft" }));
    expect((await within(dialog).findAllByText("Required")).length).toBeGreaterThanOrEqual(3);
    expect(within(dialog).getByText("Choose at least one status")).toBeInTheDocument();
    expect(targets.create).not.toHaveBeenCalled();
  });

  it("new definition: a derived formula is previewed and the structured spec is sent", async () => {
    const create = vi.fn().mockResolvedValue({ ...draft, id: 9 });
    setup([], { targets: { create } });
    await userEvent.click(await screen.findByRole("button", { name: /new definition/i }));
    const dialog = screen.getByRole("dialog", { name: "New target definition" });
    await userEvent.type(within(dialog).getByLabelText("Name"), "derived-demand");
    await userEvent.type(within(dialog).getByLabelText("Description"), "Received power plus local generation");
    await userEvent.selectOptions(within(dialog).getByLabelText(/how is demand obtained/i), "DERIVED");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add term" }));
    await userEvent.type(within(dialog).getByLabelText("Coefficient"), "1");
    await userEvent.selectOptions(within(dialog).getByLabelText(/how are feeder values combined/i), "SUM");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "APPROVED" }));
    expect(within(dialog).getByText(/demand = received_from_grid_mw/i)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save draft" }));
    expect(create).toHaveBeenCalledWith(expect.objectContaining({
      name: "derived-demand", source_semantics: "DERIVED", feeder_aggregation: "SUM", eligible_statuses: ["APPROVED"], timezone: "Asia/Dhaka",
      spec: { type: "LINEAR", terms: [{ column: "received_from_grid_mw", coefficient: 1 }] },
    }));
  });

  it("new definition: the official demand preset sends the 4-component DERIVED formula as a DRAFT", async () => {
    const create = vi.fn().mockResolvedValue({ ...draft, id: 9 });
    setup([], { targets: { create } });
    await userEvent.click(await screen.findByRole("button", { name: /new definition/i }));
    const dialog = screen.getByRole("dialog", { name: "New target definition" });
    await userEvent.type(within(dialog).getByLabelText("Name"), "OFFICIAL-demand");
    await userEvent.type(within(dialog).getByLabelText("Description"), "Official demand per PBS hour");
    await userEvent.click(within(dialog).getByRole("button", { name: "Use the official demand formula" }));
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "APPROVED" }));
    expect(within(dialog).getByText(/demand = local_generation_mw \+ received_from_grid_mw \+ loadshed_mw \+ loss_mw/)).toBeInTheDocument();
    for (const sel of within(dialog).getAllByRole("combobox", { name: "Value" })) {
      expect(within(sel).queryByRole("option", { name: "demand_mw" })).toBeNull();          // never offered
    }
    await userEvent.click(within(dialog).getByRole("button", { name: "Save draft" }));
    expect(create).toHaveBeenCalledWith(expect.objectContaining({
      source_semantics: "DERIVED", feeder_aggregation: "SUM", spec: { type: "LINEAR", terms: [
        { column: "local_generation_mw", coefficient: 1 }, { column: "received_from_grid_mw", coefficient: 1 },
        { column: "loadshed_mw", coefficient: 1 }, { column: "loss_mw", coefficient: 1 }] },
    }));
  });

  it("an old demand_mw draft: approval explains the refusal and editing cannot save it unchanged", async () => {
    const old = target({ id: 3, name: "old-demand", spec: { type: "COLUMN", column: "demand_mw" } });
    const { targets } = setup([old]);
    await userEvent.click(await screen.findByRole("button", { name: "Approve old-demand v1" }));
    const approveDialog = screen.getByRole("dialog", { name: "Approve old-demand v1" });
    expect(within(approveDialog).getByText("This definition cannot be approved")).toBeInTheDocument();
    await userEvent.click(within(approveDialog).getByRole("button", { name: "Cancel" }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit old-demand v1" }));
    const dialog = screen.getByRole("dialog", { name: "Edit draft definition" });
    expect(within(dialog).getByLabelText(/which recorded value is demand/i)).toHaveValue("demand_mw");   // shown as stored
    await userEvent.click(within(dialog).getByRole("button", { name: "Save draft" }));
    expect((await within(dialog).findAllByText(/mixes historical operator-entered demand/)).length).toBeGreaterThan(0);
    expect(targets.update).not.toHaveBeenCalled();
    expect(targets.approve).not.toHaveBeenCalled();
  });

  it("editing a draft: clearing the hour convention sends an explicit null and never the name", async () => {
    const withConvention = target({ id: 1, version: 1, hour_convention: "HOUR_BEGINNING" });
    const update = vi.fn().mockResolvedValue(withConvention);
    setup([withConvention], { targets: { update } });
    await userEvent.click(await screen.findByRole("button", { name: "Edit pbs-demand v1" }));
    const dialog = screen.getByRole("dialog", { name: "Edit draft definition" });
    expect(within(dialog).getByLabelText(/hour convention/i)).toHaveValue("HOUR_BEGINNING");
    await userEvent.selectOptions(within(dialog).getByLabelText(/hour convention/i), "");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save draft" }));
    expect(update).toHaveBeenCalledTimes(1);
    const [id, body] = update.mock.calls[0] as [number, Record<string, unknown>];
    expect(id).toBe(1);
    expect(body["hour_convention"]).toBeNull();
    expect("name" in body).toBe(false);
  });

  it("retire needs a reason of at least 5 characters", async () => {
    const retire = vi.fn().mockResolvedValue({ ...approved, status: "RETIRED" });
    setup([approved], { targets: { retire } });
    await userEvent.click(await screen.findByRole("button", { name: "Retire pbs-demand v2" }));
    const dialog = screen.getByRole("dialog", { name: "Retire definition" });
    const confirm = within(dialog).getByRole("button", { name: "Retire" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Reason"), "replaced by v3");
    await userEvent.click(confirm);
    expect(retire).toHaveBeenCalledWith(2, "replaced by v3");
  });
});

describe("TargetsPage: data-quality explorer", () => {
  it("labels a draft EXPERIMENTAL, requires an hour convention for it, and sends the override", async () => {
    const dataQuality = vi.fn().mockResolvedValue(quality(draft, false));
    setup([draft, approved], { dataQuality });
    await userEvent.click(await screen.findByRole("tab", { name: "Data quality" }));
    await within(screen.getByLabelText("Definition")).findByRole("option", { name: "pbs-demand v1 (DRAFT)" });
    await userEvent.selectOptions(screen.getByLabelText("Definition"), "1");
    await userEvent.selectOptions(screen.getByLabelText("PBS"), "5");
    await userEvent.click(screen.getByRole("button", { name: "Show data quality" }));
    expect(await screen.findByText(/no hour convention yet: choose one to explore/i)).toBeInTheDocument();
    expect(dataQuality).not.toHaveBeenCalled();
    await userEvent.selectOptions(screen.getByLabelText(/hour convention for exploration/i), "HOUR_BEGINNING");
    await userEvent.click(screen.getByRole("button", { name: "Show data quality" }));
    expect(await screen.findByText(/^EXPERIMENTAL:/)).toBeInTheDocument();
    expect(dataQuality).toHaveBeenCalledWith(expect.objectContaining({ target_definition_id: 1, pbs_id: 5, hour_convention: "HOUR_BEGINNING", partial_policy: "drop" }));
    expect(screen.getByText("92.6%")).toBeInTheDocument();
    expect(screen.getByText(/annual seasonality cannot be learned/i)).toBeInTheDocument();
  });

  it("compares two definitions side by side; an approved one sends no override", async () => {
    const dataQuality = vi.fn().mockImplementation((q: { target_definition_id: number }) => Promise.resolve(q.target_definition_id === 2 ? quality(approved, true) : quality(draft, false)));
    setup([draft, approved], { dataQuality });
    await userEvent.click(await screen.findByRole("tab", { name: "Data quality" }));
    await within(screen.getByLabelText("Definition")).findByRole("option", { name: "pbs-demand v2 (APPROVED)" });
    await userEvent.selectOptions(screen.getByLabelText("Definition"), "2");
    await userEvent.selectOptions(screen.getByLabelText(/compare with/i), "1");
    await userEvent.selectOptions(screen.getByLabelText("PBS"), "5");
    await userEvent.selectOptions(screen.getByLabelText(/hour convention for exploration/i), "HOUR_BEGINNING");
    await userEvent.click(screen.getByRole("button", { name: "Show data quality" }));
    expect(await screen.findByRole("region", { name: "Data quality for pbs-demand v2" })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Data quality for pbs-demand v1" })).toBeInTheDocument();
    const callFor = (id: number) => dataQuality.mock.calls.map((c) => c[0] as Record<string, unknown>).find((q) => q["target_definition_id"] === id);
    expect(callFor(2)).not.toHaveProperty("hour_convention");
    expect(callFor(1)).toHaveProperty("hour_convention", "HOUR_BEGINNING");
    expect(await screen.findByText(/Based on the approved definition pbs-demand v2/)).toBeInTheDocument();
  });

  it("refuses to compare a definition with itself", async () => {
    const dataQuality = vi.fn();
    setup([approved], { dataQuality });
    await userEvent.click(await screen.findByRole("tab", { name: "Data quality" }));
    await within(screen.getByLabelText("Definition")).findByRole("option", { name: "pbs-demand v2 (APPROVED)" });
    await userEvent.selectOptions(screen.getByLabelText("Definition"), "2");
    await userEvent.selectOptions(screen.getByLabelText(/compare with/i), "2");
    await userEvent.selectOptions(screen.getByLabelText("PBS"), "5");
    await userEvent.click(screen.getByRole("button", { name: "Show data quality" }));
    expect(await screen.findByText("Choose a different definition to compare")).toBeInTheDocument();
    expect(dataQuality).not.toHaveBeenCalled();
  });
});
