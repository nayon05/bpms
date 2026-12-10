// Automated accessibility checks (axe-core through vitest-axe) on the screens people use most. They catch missing labels, bad ARIA,
// unnamed buttons and broken table markup. They do NOT replace a keyboard / screen-reader walkthrough (backlog A4) or a contrast check.
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, vi } from "vitest";
import type { Page, Pbs, UserRecord, Zone } from "./api/types";
import { LoginPage } from "./features/auth/LoginPage";
import { ProfilePage } from "./features/auth/ProfilePage";
import { QualityExplorer } from "./features/forecasting/QualityExplorer";
import { AssignmentsPage } from "./features/master-data/AssignmentsPage";
import { ZonesPage } from "./features/master-data/ZonesPage";
import { UsersPage } from "./features/users/UsersPage";
import { makeUser } from "./lib/testing";
import { expectNoA11yViolations } from "./test-a11y";
import { fakeApi, renderWithProviders } from "./test-utils";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 25, offset: 0 });
const pbs = (id: number, code: string) => ({ id, zone_id: 1, code, name: `Pbs ${code}` }) as unknown as Pbs;
const user = (id: number, email: string, role: string, pbsId: number | null, active = true): UserRecord => ({
  id, email, full_name: `Name ${id}`, pbs_id: pbsId, roles: [role], is_active: active, created_at: "2026-10-01T00:00:00Z",
});

describe("accessibility (axe-core)", () => {
  it("sign-in form, including its validation errors", async () => {
    renderWithProviders(<LoginPage />, { login: vi.fn() });
    await expectNoA11yViolations();
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByText("Enter your email");
    await expectNoA11yViolations();                                    // aria-invalid / aria-describedby must stay valid
  });

  it("profile page with the forced password-change notice", async () => {
    renderWithProviders(<ProfilePage />, {
      user: { ...makeUser("PBS_OPERATOR"), must_change_password: true }, api: fakeApi({ auth: { changePassword: vi.fn() } }),
    });
    await screen.findByText("Change your temporary password to continue");
    await expectNoA11yViolations();
  });

  it("a data table (zones) for a manager, and its create dialog", async () => {
    const zone: Zone = { id: 1, code: "N", name: "North" };
    renderWithProviders(<ZonesPage />, { user: makeUser("SUPER_ADMIN"), api: fakeApi({ zones: { list: vi.fn().mockResolvedValue(page([zone])) } }) });
    await screen.findByText("North");
    await expectNoA11yViolations();
    await userEvent.click(screen.getByRole("button", { name: /add zone/i }));
    await screen.findByRole("dialog");
    await expectNoA11yViolations();
  });

  it("users list with badges and row actions", async () => {
    const rows = [
      user(20, "op@example.test", "PBS_OPERATOR", 10),
      { ...user(21, "locked@example.test", "PBS_OPERATOR", 10), locked_until: "2026-11-07T12:15:00Z", must_change_password: true },
      user(22, "off@example.test", "PBS_REPORT_VIEWER", 10, false),
    ];
    const api = fakeApi({
      users: { list: vi.fn().mockResolvedValue(page(rows)), create: vi.fn(), update: vi.fn(), resetPassword: vi.fn(), unlock: vi.fn() },
      pbs: { list: vi.fn().mockResolvedValue(page([pbs(10, "P10")])) },
    });
    renderWithProviders(<UsersPage />, { user: makeUser("PBS_ADMIN", 10, 2), api });
    await screen.findByText("op@example.test");
    await expectNoA11yViolations();
  });

  it("the reassign dialog (a multi-field form with a date and a textarea)", async () => {
    const empty = page<never>([]);
    const api = fakeApi({
      assignments: { list: vi.fn().mockResolvedValue(empty) },
      pbs: { list: vi.fn().mockResolvedValue(page([pbs(3, "P3")])) },
      feeders: { list: vi.fn().mockResolvedValue(page([{ id: 7, grid_id: 1, code: "F7", name: "Feeder seven" }])) },
      grids: { list: vi.fn().mockResolvedValue(page([{ id: 1, code: "G1", name: "Grid one" }])) },
    });
    renderWithProviders(<AssignmentsPage />, { user: makeUser("SUPER_ADMIN"), api });
    await userEvent.click(await screen.findByRole("button", { name: "Reassign a feeder" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.selectOptions(within(dialog).getByLabelText("Grid"), "1");      // grid first, then feeder (phase 4)
    await userEvent.selectOptions(within(dialog).getByLabelText("Feeder"), "7");
    fireEvent.change(within(dialog).getByLabelText("New assignment starts on"), { target: { value: "2026-05-01" } });
    await expectNoA11yViolations(dialog);
  });

  it("the data-quality explorer form", async () => {
    const api = fakeApi({
      pbs: { list: vi.fn().mockResolvedValue(page([pbs(3, "P3")])) },
      forecasting: { targets: { list: vi.fn().mockResolvedValue(page([{ id: 1, name: "Reported demand", version: 1, status: "APPROVED" }])) } },
    });
    renderWithProviders(<QualityExplorer />, { user: makeUser("SUPER_ADMIN"), api });
    await screen.findAllByRole("option", { name: /Reported demand v1/ });      // listed in both selectors
    await expectNoA11yViolations();
  });
});
