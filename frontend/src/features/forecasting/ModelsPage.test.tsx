import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { EvaluationSummary, ModelDetail, ModelOut, Page, Pbs } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { ModelsPage } from "./ModelsPage";

const summary: EvaluationSummary = {
  candidate: { n: 900, mae: 1.2, rmse: 1.8, wape: 0.0567, bias: 0.1, bias_pct: -1.2 },
  best_baseline: "SEASONAL_NAIVE_24", improvement_vs_best_baseline_pct: 12.3, n_folds_used: 4, test_rows: 900, span_days: 70,
  limitations: ["Only 70 days of history"],
  horizon_1: { horizon: 1, n: 450, wape: 0.04, mae: 0.9, improvement_vs_best_baseline_pct: 20 },
  horizon_24: null,
};
const model = (over: Partial<ModelOut>): ModelOut => ({
  id: 1, target_definition_id: 3, pbs_id: 5, training_run_id: 9, algorithm: "hist_gbr", status: "CANDIDATE", dataset_hash: "abcdef0123456789",
  data_cutoff: "2026-10-01T00:00:00+06:00", evaluation_summary: summary, acceptance: null, supersedes_id: null, promoted_by: null,
  promoted_at: null, archived_at: null, archive_reason: null, created_at: "2026-10-02T00:00:00+06:00", ...over,
});
const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 25, offset: 0 });
const pbsRow = { id: 5, zone_id: 1, code: "P5", name: "Pbs Five" } as unknown as Pbs;

const candidate = model({ id: 11 });
const active = model({ id: 12, status: "ACTIVE", supersedes_id: 4, promoted_at: "2026-10-03T00:00:00+06:00" });
const firstActive = model({ id: 13, status: "ACTIVE", supersedes_id: null });

function setup(items: ModelOut[], extra: Record<string, unknown> = {}, role: Parameters<typeof makeUser>[0] = "SUPER_ADMIN") {
  const list = vi.fn().mockResolvedValue(page(items));
  const models = { list, get: vi.fn(), promote: vi.fn(), rollback: vi.fn(), reject: vi.fn(), ...extra };
  const api = fakeApi({ forecasting: { models }, pbs: { list: vi.fn().mockResolvedValue(page([pbsRow])) } });
  renderWithProviders(<ModelsPage />, { user: makeUser(role), api });
  return { models };
}

describe("ModelsPage", () => {
  it("offers registry actions only to users with forecast:promote", async () => {
    setup([candidate, active, firstActive], {}, "PBS_ADMIN");
    expect(await screen.findByText("#11")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /details of model/i })).toHaveLength(3);
    expect(screen.queryByRole("button", { name: /^promote model/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^reject model/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /roll back model/i })).not.toBeInTheDocument();
  });

  it("shows the right action per status for a super admin", async () => {
    setup([candidate, active, firstActive]);
    await screen.findByText("#11");
    expect(screen.getByRole("button", { name: "Promote model 11" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject model 11" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Roll back model 12" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Roll back model 13" })).not.toBeInTheDocument();   // nothing to roll back to
    expect(screen.queryByRole("button", { name: "Promote model 12" })).not.toBeInTheDocument();
  });

  it("shows an empty state and sends the status filter under the backend's parameter name", async () => {
    const { models } = setup([]);
    expect(await screen.findByText("No models match these filters.")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Status"), "CANDIDATE");
    await vi.waitFor(() => expect(models.list).toHaveBeenLastCalledWith(expect.objectContaining({ status_filter: "CANDIDATE" })));
  });

  it("promote: every field starts empty, empty input is rejected, and nothing is sent", async () => {
    const { models } = setup([candidate]);
    await userEvent.click(await screen.findByRole("button", { name: "Promote model 11" }));
    const dialog = screen.getByRole("dialog", { name: "Promote model #11" });
    for (const input of within(dialog).getAllByRole("textbox")) expect(input).toHaveValue("");
    await userEvent.click(within(dialog).getByRole("button", { name: "Promote" }));
    expect((await within(dialog).findAllByText("Required")).length).toBe(5);
    expect(models.promote).not.toHaveBeenCalled();
  });

  it("promote: sends the explicit numeric criteria", async () => {
    const promote = vi.fn().mockResolvedValue({ ...candidate, status: "ACTIVE" });
    setup([candidate], { promote });
    await userEvent.click(await screen.findByRole("button", { name: "Promote model 11" }));
    const dialog = screen.getByRole("dialog", { name: "Promote model #11" });
    await userEvent.type(within(dialog).getByLabelText(/minimum wape improvement/i), "5");
    await userEvent.type(within(dialog).getByLabelText(/maximum absolute bias/i), "3");
    await userEvent.type(within(dialog).getByLabelText(/minimum evaluation folds/i), "4");
    await userEvent.type(within(dialog).getByLabelText(/minimum test rows/i), "500");
    await userEvent.type(within(dialog).getByLabelText(/required horizons/i), "1, 24");
    await userEvent.click(within(dialog).getByRole("button", { name: "Promote" }));
    expect(promote).toHaveBeenCalledWith(11, { min_relative_wape_improvement_pct: 5, max_abs_bias_pct: 3, min_folds: 4, min_test_rows: 500, required_horizons: [1, 24] });
  });

  it("promote: lists the checks the server says failed", async () => {
    const message = "Acceptance criteria not met: folds_used (observed 2, required 4); improvement_at_horizon_24_pct (observed None, required 5.0)";
    const promote = vi.fn().mockRejectedValue(new ApiError(409, "conflict", message));
    setup([candidate], { promote });
    await userEvent.click(await screen.findByRole("button", { name: "Promote model 11" }));
    const dialog = screen.getByRole("dialog", { name: "Promote model #11" });
    await userEvent.type(within(dialog).getByLabelText(/minimum wape improvement/i), "5");
    await userEvent.type(within(dialog).getByLabelText(/maximum absolute bias/i), "3");
    await userEvent.type(within(dialog).getByLabelText(/minimum evaluation folds/i), "4");
    await userEvent.type(within(dialog).getByLabelText(/minimum test rows/i), "500");
    await userEvent.type(within(dialog).getByLabelText(/required horizons/i), "24");
    await userEvent.click(within(dialog).getByRole("button", { name: "Promote" }));
    expect(await within(dialog).findByText(/Evaluation folds used: observed 2, required 4/)).toBeInTheDocument();
    expect(within(dialog).getByText(/24-hour horizon.*observed \u2014, required 5\.0/)).toBeInTheDocument();
    expect(dialog).toHaveAttribute("open");
  });

  it("reject: needs a reason of at least 5 characters, then sends it trimmed", async () => {
    const reject = vi.fn().mockResolvedValue({ ...candidate, status: "REJECTED" });
    setup([candidate], { reject });
    await userEvent.click(await screen.findByRole("button", { name: "Reject model 11" }));
    const dialog = screen.getByRole("dialog", { name: "Reject candidate" });
    const confirm = within(dialog).getByRole("button", { name: "Reject" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Reason"), " abc ");
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Reason"), "defg ");
    expect(confirm).toBeEnabled();
    await userEvent.click(confirm);
    expect(reject).toHaveBeenCalledWith(11, "abc defg");
  });

  it("roll back: asks for confirmation first and shows a refusal from the server", async () => {
    const rollback = vi.fn().mockRejectedValue(new ApiError(409, "conflict", "The previous version is REJECTED and cannot be restored"));
    setup([active], { rollback });
    await userEvent.click(await screen.findByRole("button", { name: "Roll back model 12" }));
    expect(rollback).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog", { name: "Roll back model" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Roll back" }));
    expect(rollback).toHaveBeenCalledWith(12);
    expect(await within(dialog).findByText(/cannot be restored/)).toBeInTheDocument();
  });

  it("details: shows measured figures, dashes for missing horizons, and the limitations", async () => {
    const detail = { ...candidate, evaluation: {}, feature_spec: {}, hyperparameters: {} } as ModelDetail;
    setup([candidate], { get: vi.fn().mockResolvedValue(detail) });
    await userEvent.click(await screen.findByRole("button", { name: "Details of model 11" }));
    const dialog = await screen.findByRole("dialog", { name: "Model #11" });
    expect(await within(dialog).findByText("Only 70 days of history")).toBeInTheDocument();
    expect(within(dialog).getByRole("region", { name: "24 hours ahead" })).toHaveTextContent("Not evaluated at this horizon.");
    expect(within(dialog).getByRole("region", { name: "Next hour" })).toHaveTextContent("4.0%");
    expect(within(dialog).getByText(/not a guarantee/i)).toBeInTheDocument();
  });

  it("opens the evaluation of the model named in the URL (deep link from the dashboard)", async () => {
    const detail = { ...candidate, evaluation: {}, feature_spec: {}, hyperparameters: {} } as ModelDetail;
    const list = vi.fn().mockResolvedValue(page([candidate]));
    const models = { list, get: vi.fn().mockResolvedValue(detail), promote: vi.fn(), rollback: vi.fn(), reject: vi.fn() };
    renderWithProviders(<ModelsPage />, {
      user: makeUser("PBS_REPORT_VIEWER"), route: "/?model=11&pbs=5",
      api: fakeApi({ forecasting: { models }, pbs: { list: vi.fn().mockResolvedValue(page([pbsRow])) } }),
    });
    const dialog = await screen.findByRole("dialog", { name: "Model #11" });
    expect(await within(dialog).findByText("Only 70 days of history")).toBeInTheDocument();
    expect(models.get).toHaveBeenCalledWith(11);
    expect(list).toHaveBeenCalledWith(expect.objectContaining({ pbs_id: 5 }));
  });

  it("ignores a junk model parameter instead of opening anything", async () => {
    const models = { list: vi.fn().mockResolvedValue(page([candidate])), get: vi.fn(), promote: vi.fn(), rollback: vi.fn(), reject: vi.fn() };
    renderWithProviders(<ModelsPage />, {
      user: makeUser("PBS_REPORT_VIEWER"), route: "/?model=abc",
      api: fakeApi({ forecasting: { models }, pbs: { list: vi.fn().mockResolvedValue(page([pbsRow])) } }),
    });
    expect(await screen.findByText("#11")).toBeInTheDocument();
    expect(models.get).not.toHaveBeenCalled();
  });

  it("shows the access message when the list is forbidden", async () => {
    const list = vi.fn().mockRejectedValue(new ApiError(403, "forbidden", "Missing permission"));
    renderWithProviders(<ModelsPage />, { user: makeUser("PBS_OPERATOR"), api: fakeApi({ forecasting: { models: { list } }, pbs: { list: vi.fn().mockResolvedValue(page([])) } }) });
    expect(await screen.findByText(/do not have access/i)).toBeInTheDocument();
  });
});
