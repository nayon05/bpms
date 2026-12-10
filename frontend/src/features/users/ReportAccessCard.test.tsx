import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { ReportViewerGrant } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { ReportAccessCard } from "./ReportAccessCard";

const g = (o: Partial<ReportViewerGrant>): ReportViewerGrant => ({
  id: 1, user_id: 5, user_email: "viewer@example.test", pbs_id: 2, pbs_code: "PB", pbs_name: "PBS B", valid_to: null,
  reason: "regional audit", granted_by: 1, granted_at: "2026-12-01T04:00:00Z", revoked_at: null, revoked_by: null, revoke_reason: null,
  state: "ACTIVE", ...o,
});
const page = <T,>(items: T[]) => ({ items, total: items.length, limit: 200, offset: 0 });
const viewer = { id: 5, email: "viewer@example.test", full_name: "V", pbs_id: null, roles: ["REB_REPORT_VIEWER"], is_active: true, created_at: "2026-01-01T00:00:00Z" };
const PBS = [{ id: 1, code: "PA", name: "PBS A" }, { id: 2, code: "PB", name: "PBS B" }, { id: 3, code: "PC", name: "PBS C" }];

function setup(grants = [g({}), g({ id: 2, pbs_id: 3, pbs_code: "PC", pbs_name: "PBS C", state: "REVOKED", revoked_at: "2026-12-05T04:00:00Z",
  revoke_reason: "automatic: organization or PBS changed" })]) {
  const list = vi.fn().mockResolvedValue(page(grants));
  const grant = vi.fn().mockResolvedValue(g({}));
  const revoke = vi.fn().mockResolvedValue(g({ state: "REVOKED" }));
  const users = vi.fn().mockResolvedValue(page([viewer]));
  renderWithProviders(<ReportAccessCard />, {
    user: makeUser("SUPER_ADMIN"),
    api: fakeApi({ reportAccess: { list, grant, revoke }, users: { list: users },
                   pbs: { list: vi.fn().mockResolvedValue(page(PBS)) } }),
  });
  return { list, grant, revoke, users };
}
const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("ReportAccessCard", () => {
  it("lists grants with their state, end date and who revoked them, and offers revoke only on unrevoked ones", async () => {
    const { list } = setup();
    const table = await screen.findByRole("table", { name: "Report viewer grants" });
    expect(within(table).getByText("PB PBS B")).toBeInTheDocument();
    expect(within(table).getAllByText("Until revoked", { selector: "td" })).toHaveLength(2);
    expect(within(table).getByText(/Automatic: automatic: organization or PBS changed/)).toBeInTheDocument();
    expect(within(table).getAllByRole("button", { name: "Revoke" })).toHaveLength(1);
    expect(list).toHaveBeenCalledWith({ include_ended: false, limit: 200 });
    await userEvent.click(screen.getByLabelText("Show ended and revoked"));
    await waitFor(() => expect(list).toHaveBeenCalledWith({ include_ended: true, limit: 200 }));
  });

  it("offers only REB report viewers and refuses a missing PBS and reason before sending", async () => {
    const { grant, users } = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Grant a PBS" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByRole("option", { name: "viewer@example.test" });
    expect(users).toHaveBeenCalledWith({ role: "REB_REPORT_VIEWER", is_active: true, limit: 200 });
    fill("Report viewer", "5");
    await userEvent.click(within(dialog).getByRole("button", { name: "Grant" }));
    expect(await within(dialog).findByText("Choose a PBS.")).toBeInTheDocument();
    expect(within(dialog).getByText(/at least 3 characters/)).toBeInTheDocument();
    expect(grant).not.toHaveBeenCalled();
  });

  it("sends exactly the viewer, the PBS, the optional end date and the trimmed reason", async () => {
    const { grant } = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Grant a PBS" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByRole("option", { name: "viewer@example.test" });
    fill("Report viewer", "5");
    await within(dialog).findByRole("option", { name: "PC PBS C" });
    fill("PBS (read-only)", "3");
    fill("Until (optional, Asia/Dhaka, inclusive)", "2099-01-31");
    fill("Reason", "  zone audit  ");
    await userEvent.click(within(dialog).getByRole("button", { name: "Grant" }));
    await waitFor(() => expect(grant).toHaveBeenCalledWith({ user_id: 5, pbs_id: 3, valid_to: "2099-01-31", reason: "zone audit" }));
  });

  it("revokes with a reason", async () => {
    const { revoke } = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Revoke" }));
    const dialog = await screen.findByRole("dialog");
    fill("Reason", "audit over");
    await userEvent.click(within(dialog).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(revoke).toHaveBeenCalledWith(1, "audit over"));
  });

  it("says so when the viewer list cannot be loaded", async () => {
    renderWithProviders(<ReportAccessCard />, {
      user: makeUser("SUPER_ADMIN"),
      api: fakeApi({ reportAccess: { list: vi.fn().mockResolvedValue(page([])), grant: vi.fn(), revoke: vi.fn() },
                     users: { list: vi.fn().mockRejectedValue(new Error("boom")) }, pbs: { list: vi.fn().mockResolvedValue(page(PBS)) } }),
    });
    await userEvent.click(await screen.findByRole("button", { name: "Grant a PBS" }));
    expect(await screen.findByText(/report viewers could not be loaded/)).toBeInTheDocument();
  });
});
