import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { Page, Pbs, UserCreatedRecord, UserRecord } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { UsersPage } from "./UsersPage";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 25, offset: 0 });
const pbs = (id: number, code: string) => ({ id, zone_id: 1, code, name: `Pbs ${code}` }) as unknown as Pbs;
const rec = (id: number, email: string, role: string, pbsId: number | null, active = true): UserRecord => ({
  id, email, full_name: `Name ${id}`, pbs_id: pbsId, roles: [role], is_active: active, created_at: "2026-10-01T00:00:00Z",
});

// ids line up with makeUser(role, pbs, id): the signed-in user is id 1 (super) or id 2 (PBS admin)
const SELF_ADMIN = rec(2, "pbs_admin@example.test", "PBS_ADMIN", 10);
const OPERATOR = rec(20, "op@example.test", "PBS_OPERATOR", 10);
const VIEWER = rec(21, "viewer@example.test", "PBS_REPORT_VIEWER", 10, false);
const OTHER_ADMIN = rec(22, "admin2@example.test", "PBS_ADMIN", 10);
const BOSS = rec(1, "super_admin@example.test", "SUPER_ADMIN", null);

const ACTIONS = ["CREATE", "EDIT", "DEACTIVATE", "RESET_PASSWORD", "UNLOCK"];
const ALL_GRANTS = ["PBS_OPERATOR", "PBS_REPORT_VIEWER"].flatMap((role) => ACTIONS.map((action) => ({ role, action })));
const currentDelegation = (grants = ALL_GRANTS) =>
  vi.fn().mockResolvedValue({ version_no: 1, roles: ["PBS_OPERATOR", "PBS_REPORT_VIEWER"], actions: ACTIONS, grants });
const v1 = { id: 1, version_no: 1, grants: ALL_GRANTS, effective_from: "2000-01-01T00:00:00Z", reason: "Baseline", created_by: null, current: true };

function setup(items: UserRecord[], role: Parameters<typeof makeUser>[0], extra: Record<string, unknown> = {}, id = role === "SUPER_ADMIN" ? 1 : 2,
  current = currentDelegation()) {
  const list = vi.fn().mockResolvedValue(page(items));
  const users = { list, create: vi.fn(), update: vi.fn(), resetPassword: vi.fn(), ...extra };
  const api = fakeApi({ users, pbs: { list: vi.fn().mockResolvedValue(page([pbs(10, "P10"), pbs(11, "P11")])) },
                       reportAccess: { list: vi.fn().mockResolvedValue(page([])), grant: vi.fn(), revoke: vi.fn() },
                       adminDelegation: { current, change: vi.fn(),
                         overview: vi.fn().mockResolvedValue({ roles: ["PBS_OPERATOR", "PBS_REPORT_VIEWER"], actions: ACTIONS, current: v1, versions: [v1] }) } });
  renderWithProviders(<UsersPage />, { user: makeUser(role, role === "SUPER_ADMIN" ? null : 10, id), api });
  return users;
}

describe("UsersPage", () => {
  it("offers only the actions the rules allow, row by row", async () => {
    setup([SELF_ADMIN, OPERATOR, VIEWER, OTHER_ADMIN], "PBS_ADMIN");
    await screen.findByText("op@example.test");
    expect(screen.getByRole("button", { name: "Edit op@example.test" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Deactivate op@example.test" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reactivate viewer@example.test" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reset password of op@example.test" })).toBeInTheDocument();
    // another admin: nothing; oneself: rename only
    expect(screen.queryByRole("button", { name: /admin2@example.test/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit pbs_admin@example.test" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Deactivate pbs_admin@example.test" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reset password of pbs_admin@example.test" })).not.toBeInTheDocument();
  });

  it("a super admin can manage admins but still not deactivate or reset themselves", async () => {
    setup([BOSS, OTHER_ADMIN], "SUPER_ADMIN");
    await screen.findByText("admin2@example.test");
    expect(screen.getByRole("button", { name: "Deactivate admin2@example.test" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit super_admin@example.test" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Deactivate super_admin@example.test" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reset password of super_admin@example.test" })).not.toBeInTheDocument();
  });

  it("explains scope in words and shows passwords are never listed", async () => {
    setup([OPERATOR], "PBS_ADMIN");
    expect(await screen.findByText(/Accounts of your own PBS/)).toBeInTheDocument();
    expect(screen.getByText(/Passwords are never shown here/)).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /password/i })).not.toBeInTheDocument();
  });

  it("only a super admin gets the PBS filter", async () => {
    setup([OPERATOR], "PBS_ADMIN");
    await screen.findByText("op@example.test");
    expect(screen.queryByLabelText("PBS")).not.toBeInTheDocument();
  });

  it("filters are sent under the backend's parameter names", async () => {
    const users = setup([OPERATOR], "SUPER_ADMIN");
    await screen.findByText("op@example.test");
    await userEvent.selectOptions(screen.getByLabelText("Role"), "PBS_OPERATOR");
    await userEvent.selectOptions(screen.getByLabelText("Status"), "inactive");
    await waitFor(() => expect(users.list).toHaveBeenLastCalledWith(expect.objectContaining({ role: "PBS_OPERATOR", is_active: false })));
  });

  it("creating a user: a PBS admin is only offered operator and viewer and no PBS field; the password is shown once", async () => {
    const created: UserCreatedRecord = { ...rec(30, "new@example.test", "PBS_OPERATOR", 10), temporary_password: "Temp-Pass-123456" };
    const create = vi.fn().mockResolvedValue(created);
    setup([OPERATOR], "PBS_ADMIN", { create });
    await userEvent.click(await screen.findByRole("button", { name: "New user" }));
    const dialog = screen.getByRole("dialog", { name: "New user" });
    const options = within(within(dialog).getByLabelText("Role")).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["Choose a role…", "PBS operator", "PBS report viewer"]);
    expect(within(dialog).queryByLabelText("PBS")).not.toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText("Email"), "new@example.test");
    await userEvent.type(within(dialog).getByLabelText("Full name"), "New Person");
    await userEvent.selectOptions(within(dialog).getByLabelText("Role"), "PBS_OPERATOR");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create user" }));
    expect(create).toHaveBeenCalledWith({ email: "new@example.test", full_name: "New Person", role: "PBS_OPERATOR" });
    const shown = await screen.findByRole("dialog", { name: "User created" });
    expect(within(shown).getByTestId("temporary-password")).toHaveTextContent("Temp-Pass-123456");
    await userEvent.click(within(shown).getByRole("button", { name: "I have saved it" }));
    await waitFor(() => expect(screen.queryByText("Temp-Pass-123456")).not.toBeInTheDocument());
  });

  it("creating a user as a super admin requires a PBS for a PBS role and disables it for a super admin", async () => {
    const create = vi.fn();
    setup([BOSS], "SUPER_ADMIN", { create });
    await userEvent.click(await screen.findByRole("button", { name: "New user" }));
    const dialog = screen.getByRole("dialog", { name: "New user" });
    await userEvent.type(within(dialog).getByLabelText("Email"), "x@example.test");
    await userEvent.type(within(dialog).getByLabelText("Full name"), "X");
    await userEvent.selectOptions(within(dialog).getByLabelText("Role"), "PBS_OPERATOR");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create user" }));
    expect(await within(dialog).findByText("This role needs a PBS")).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
    await userEvent.selectOptions(within(dialog).getByLabelText("Role"), "SUPER_ADMIN");
    expect(within(dialog).getByLabelText("PBS")).toBeDisabled();
  });

  it("shows the server's message for a duplicate email and keeps the dialog open", async () => {
    const create = vi.fn().mockRejectedValue(new ApiError(409, "conflict", "A user with this email address already exists"));
    setup([OPERATOR], "PBS_ADMIN", { create });
    await userEvent.click(await screen.findByRole("button", { name: "New user" }));
    const dialog = screen.getByRole("dialog", { name: "New user" });
    await userEvent.type(within(dialog).getByLabelText("Email"), "op@example.test");
    await userEvent.type(within(dialog).getByLabelText("Full name"), "Dup");
    await userEvent.selectOptions(within(dialog).getByLabelText("Role"), "PBS_REPORT_VIEWER");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create user" }));
    expect(await within(dialog).findByText(/already exists/)).toBeInTheDocument();
    expect(dialog).toHaveAttribute("open");
  });

  it("editing sends only the changed field and the email is read-only", async () => {
    const update = vi.fn().mockResolvedValue(OPERATOR);
    setup([OPERATOR], "PBS_ADMIN", { update });
    await userEvent.click(await screen.findByRole("button", { name: "Edit op@example.test" }));
    const dialog = screen.getByRole("dialog", { name: "Edit user" });
    expect(within(dialog).getByLabelText("Email")).toHaveAttribute("readonly");
    // D-05 role changes are kept for a PBS admin: only the roles it may assign are offered
    const roleOptions = within(within(dialog).getByRole("combobox", { name: "Role" })).getAllByRole("option").map((o) => o.textContent);
    expect(roleOptions).toEqual(["PBS operator", "PBS report viewer"]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await within(dialog).findByText("Nothing was changed")).toBeInTheDocument();
    expect(update).not.toHaveBeenCalled();
    const name = within(dialog).getByLabelText("Full name");
    await userEvent.clear(name);
    await userEvent.type(name, "Renamed");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(update).toHaveBeenCalledWith(20, { full_name: "Renamed" });
  });

  it("deactivating asks first, says it signs the person out everywhere, and then sends is_active false", async () => {
    const update = vi.fn().mockResolvedValue({ ...OPERATOR, is_active: false });
    setup([OPERATOR], "PBS_ADMIN", { update });
    await userEvent.click(await screen.findByRole("button", { name: "Deactivate op@example.test" }));
    expect(update).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog", { name: "Deactivate user" });
    expect(within(dialog).getByText(/signed out everywhere immediately/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    expect(update).toHaveBeenCalledWith(20, { is_active: false });
  });

  it("reset password: confirmation, then the temporary password is shown once with its consequences", async () => {
    const resetPassword = vi.fn().mockResolvedValue({ user_id: 20, temporary_password: "Reset-Pass-987654" });
    setup([OPERATOR], "PBS_ADMIN", { resetPassword });
    await userEvent.click(await screen.findByRole("button", { name: "Reset password of op@example.test" }));
    expect(resetPassword).not.toHaveBeenCalled();
    await userEvent.click(within(screen.getByRole("dialog", { name: "Reset password" })).getByRole("button", { name: "Reset password" }));
    const shown = await screen.findByRole("dialog", { name: "Password reset" });
    expect(within(shown).getByTestId("temporary-password")).toHaveTextContent("Reset-Pass-987654");
    expect(within(shown).getByText(/sessions were ended/)).toBeInTheDocument();
    await userEvent.click(within(shown).getByRole("button", { name: "I have saved it" }));
    await waitFor(() => expect(screen.queryByText("Reset-Pass-987654")).not.toBeInTheDocument());
  });

  it("a refused action shows the server's reason", async () => {
    const update = vi.fn().mockRejectedValue(new ApiError(409, "conflict", "This is the last active super admin; the system would have none left"));
    setup([OTHER_ADMIN], "SUPER_ADMIN", { update });
    await userEvent.click(await screen.findByRole("button", { name: "Deactivate admin2@example.test" }));
    await userEvent.click(within(screen.getByRole("dialog", { name: "Deactivate user" })).getByRole("button", { name: "Deactivate" }));
    const dialog = screen.getByRole("dialog", { name: "Deactivate user" });
    expect(await within(dialog).findByText(/This is the last active super admin/)).toBeInTheDocument();
  });

  it("shows an empty state when no user matches", async () => {
    setup([], "SUPER_ADMIN");
    expect(await screen.findByText("No users match these filters.")).toBeInTheDocument();
  });

  it("shows the access message when the list is refused", async () => {
    const list = vi.fn().mockRejectedValue(new ApiError(403, "forbidden", "Missing permission"));
    renderWithProviders(<UsersPage />, { user: makeUser("PBS_OPERATOR"), api: fakeApi({ users: { list }, pbs: { list: vi.fn().mockResolvedValue(page([])) } }) });
    expect(await screen.findByText(/do not have access/i)).toBeInTheDocument();
  });
});

describe("UsersPage account state", () => {
  const LOCKED = { ...OPERATOR, locked_until: "2026-11-07T12:15:00Z" };
  const PENDING = { ...rec(23, "fresh@example.test", "PBS_OPERATOR", 10), must_change_password: true };

  it("shows who is locked and who still holds a temporary password, and nothing for everyone else", async () => {
    setup([LOCKED, PENDING, VIEWER], "PBS_ADMIN");
    await screen.findByText("op@example.test");
    const row = (email: string) => screen.getByText(email).closest("tr") as HTMLElement;
    expect(within(row("op@example.test")).getByText(/Locked until/)).toBeInTheDocument();
    expect(within(row("fresh@example.test")).getByText("Password change pending")).toBeInTheDocument();
    expect(within(row("viewer@example.test")).queryByText(/Locked until/)).not.toBeInTheDocument();
    expect(within(row("viewer@example.test")).queryByText("Password change pending")).not.toBeInTheDocument();
  });

  it("offers Unlock only on a locked row and sends the unlock request without any password", async () => {
    const unlock = vi.fn().mockResolvedValue(OPERATOR);
    setup([LOCKED, VIEWER], "PBS_ADMIN", { unlock });
    await screen.findByText("op@example.test");
    expect(screen.queryByRole("button", { name: "Unlock viewer@example.test" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Unlock op@example.test" }));
    await waitFor(() => expect(unlock).toHaveBeenCalledWith(20));
  });

  it("shows report viewer access to other PBS only to a Super Admin (D-04)", async () => {
    setup([BOSS], "SUPER_ADMIN");
    expect(await screen.findByRole("heading", { name: /report viewer access to other pbs/i })).toBeInTheDocument();
  });

  it("follows a restricted delegation: no New user without CREATE, only the allowed actions per role", async () => {
    const grants = [{ role: "PBS_OPERATOR", action: "UNLOCK" }, { role: "PBS_REPORT_VIEWER", action: "DEACTIVATE" }];
    setup([OPERATOR, VIEWER], "PBS_ADMIN", {}, 2, currentDelegation(grants));
    await screen.findByText("op@example.test");
    await waitFor(() => expect(screen.getByRole("button", { name: "Reactivate viewer@example.test" })).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "New user" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Edit / })).toBeNull();
    expect(screen.queryByRole("button", { name: /Deactivate op@example/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Reset password/ })).toBeNull();
  });

  it("offers a PBS admin nothing if the delegation cannot be loaded, and says why", async () => {
    setup([OPERATOR], "PBS_ADMIN", {}, 2, vi.fn().mockRejectedValue(new ApiError(500, "internal_error", "boom")));
    expect(await screen.findByText(/no account actions are offered/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Edit / })).toBeNull();
    expect(screen.queryByRole("button", { name: "New user" })).toBeNull();
  });

  it("never asks a Super Admin's screen for the delegation and shows them the matrix", async () => {
    const current = currentDelegation([]);
    setup([OPERATOR], "SUPER_ADMIN", {}, 1, current);
    expect(await screen.findByRole("heading", { name: /what pbs admins may do/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New user" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Edit op@example.test" })).toBeInTheDocument();
    expect(current).not.toHaveBeenCalled();
  });

  it("hides report viewer access from a PBS Admin", async () => {
    setup([SELF_ADMIN], "PBS_ADMIN");
    await screen.findByText("pbs_admin@example.test");
    expect(screen.queryByRole("heading", { name: /report viewer access to other pbs/i })).toBeNull();
  });

  // ---------------------------------------------------------------- R2: REB accounts and the REB admin
  const REB_SELF = rec(4, "reb_admin@example.test", "REB_ADMIN", null);
  const REB_OP: UserRecord = { ...rec(30, "rebop@example.test", "REB_OPERATOR", null), organization_id: 1 };
  const OTHER_REB_ADMIN: UserRecord = { ...rec(31, "reb2@example.test", "REB_ADMIN", null), organization_id: 1 };

  it("a REB admin manages PBS and REB accounts but nothing on super admins, REB admins or itself", async () => {
    setup([{ ...REB_SELF, organization_id: 1 }, BOSS, OTHER_REB_ADMIN, OTHER_ADMIN, REB_OP], "REB_ADMIN", {}, 4);
    await screen.findByText("rebop@example.test");
    for (const email of ["rebop@example.test", "admin2@example.test"]) {
      expect(screen.getByRole("button", { name: `Edit ${email}` })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: `Deactivate ${email}` })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: `Reset password of ${email}` })).toBeInTheDocument();
    }
    for (const email of ["super_admin@example.test", "reb2@example.test", "reb_admin@example.test"]) {
      expect(screen.queryByRole("button", { name: new RegExp(email) })).not.toBeInTheDocument();
    }
    expect(screen.getByRole("columnheader", { name: "Organization / PBS" })).toBeInTheDocument();
    expect(screen.getAllByText("BREB").length).toBeGreaterThan(0);
    expect(screen.getAllByText("REB operator").length).toBeGreaterThan(0);
  });

  it("a REB admin sees the role read-only when editing and sends only the rename", async () => {
    const update = vi.fn().mockResolvedValue(OPERATOR);
    setup([OPERATOR], "REB_ADMIN", { update }, 4);
    await userEvent.click(await screen.findByRole("button", { name: "Edit op@example.test" }));
    const dialog = screen.getByRole("dialog", { name: "Edit user" });
    expect(within(dialog).getByLabelText("Role")).toHaveAttribute("readonly");
    expect(within(dialog).getByLabelText("Role")).toHaveValue("PBS operator");
    expect(within(dialog).queryByRole("combobox", { name: "Role" })).not.toBeInTheDocument();
    expect(within(dialog).queryByLabelText("PBS")).not.toBeInTheDocument();          // no PBS moves for a REB admin
    const name = within(dialog).getByLabelText("Full name");
    await userEvent.clear(name);
    await userEvent.type(name, "Renamed");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(update).toHaveBeenCalledWith(20, { full_name: "Renamed" });
  });

  it("never asks a REB admin's screen for the PBS-admin delegation (its authority is fixed)", async () => {
    const current = vi.fn().mockRejectedValue(new Error("must not be called"));
    setup([REB_OP], "REB_ADMIN", {}, 4, current);
    expect(await screen.findByRole("button", { name: "Edit rebop@example.test" })).toBeInTheDocument();
    expect(current).not.toHaveBeenCalled();
  });

  it("a REB admin creates a REB account with no PBS field and a PBS account in a PBS it chooses; never an organization", async () => {
    const created: UserCreatedRecord = { ...REB_OP, temporary_password: "Temp-Pass-123456" };
    const create = vi.fn().mockResolvedValue(created);
    setup([REB_OP], "REB_ADMIN", { create }, 4);
    await userEvent.click(await screen.findByRole("button", { name: "New user" }));
    let dialog = screen.getByRole("dialog", { name: "New user" });
    const options = within(within(dialog).getByLabelText("Role")).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["Choose a role…", "REB operator", "REB report viewer", "PBS admin", "PBS operator", "PBS report viewer"]);
    await userEvent.type(within(dialog).getByLabelText("Email"), "new@example.test");
    await userEvent.type(within(dialog).getByLabelText("Full name"), "New Person");
    await userEvent.selectOptions(within(dialog).getByLabelText("Role"), "PBS_OPERATOR");
    await userEvent.selectOptions(await within(dialog).findByLabelText("PBS"), "11");
    await userEvent.selectOptions(within(dialog).getByLabelText("Role"), "REB_OPERATOR");
    expect(within(dialog).queryByLabelText("PBS")).not.toBeInTheDocument();
    expect(within(dialog).getByText(/Organization: BREB \(assigned automatically\)/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Create user" }));
    expect(create).toHaveBeenCalledWith({ email: "new@example.test", full_name: "New Person", role: "REB_OPERATOR" });
    await userEvent.click(within(await screen.findByRole("dialog", { name: "User created" })).getByRole("button", { name: "I have saved it" }));
    await userEvent.click(screen.getByRole("button", { name: "New user" }));
    dialog = screen.getByRole("dialog", { name: "New user" });
    await userEvent.type(within(dialog).getByLabelText("Email"), "pbs@example.test");
    await userEvent.type(within(dialog).getByLabelText("Full name"), "Pbs Person");
    await userEvent.selectOptions(within(dialog).getByLabelText("Role"), "PBS_ADMIN");
    await userEvent.selectOptions(within(dialog).getByLabelText("PBS"), "11");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create user" }));
    expect(create).toHaveBeenLastCalledWith({ email: "pbs@example.test", full_name: "Pbs Person", role: "PBS_ADMIN", pbs_id: 11 });
  });

  it("a super admin editing a REB account is offered only REB roles, sees BREB, and no PBS field", async () => {
    const update = vi.fn().mockResolvedValue(REB_OP);
    setup([REB_OP], "SUPER_ADMIN", { update });
    await userEvent.click(await screen.findByRole("button", { name: "Edit rebop@example.test" }));
    const dialog = screen.getByRole("dialog", { name: "Edit user" });
    const roleOptions = within(within(dialog).getByRole("combobox", { name: "Role" })).getAllByRole("option").map((o) => o.textContent);
    expect(roleOptions).toEqual(["REB admin", "REB operator", "REB report viewer"]);
    expect(within(dialog).queryByLabelText("PBS")).not.toBeInTheDocument();
    expect(within(dialog).getByText(/Organization: BREB/)).toBeInTheDocument();
    const name = within(dialog).getByLabelText("Full name");
    await userEvent.clear(name);
    await userEvent.type(name, "Renamed");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(update).toHaveBeenCalledWith(30, { full_name: "Renamed" });
  });
});
