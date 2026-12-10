import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CurrentUser } from "../../lib/permissions";
import { makeUser } from "../../lib/testing";
import { expectNoA11yViolations } from "../../test-a11y";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { AppLayout } from "./AppLayout";

const meta = (tz: string) => ({
  business_timezone: tz, allow_demand_entry: true, bulk_entry_max_items: 200,
  target_approval_require_distinct_user: false, report_default_statuses: [],
});

function setup(metaFn?: ReturnType<typeof vi.fn>) {
  renderWithProviders(<AppLayout />, { user: makeUser("SUPER_ADMIN"), api: fakeApi(metaFn ? { meta: metaFn } : {}) });
}

describe("AppLayout timezone notice", () => {
  it("warns on every screen when the server's business timezone is not the one the app displays", async () => {
    setup(vi.fn().mockResolvedValue(meta("UTC")));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The server's business timezone is UTC");
    expect(alert).toHaveTextContent("Asia/Dhaka");
  });

  it("shows nothing when the timezones agree", async () => {
    const fn = vi.fn().mockResolvedValue(meta("Asia/Dhaka"));
    setup(fn);
    await vi.waitFor(() => expect(fn).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows nothing (and no error) when the policy cannot be loaded", async () => {
    const fn = vi.fn().mockRejectedValue(new Error("down"));
    setup(fn);
    await vi.waitFor(() => expect(fn).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("AppLayout sidebar", () => {
  beforeEach(() => localStorage.clear());
  const show = (user: CurrentUser, route = "/") => renderWithProviders(<AppLayout />, { user, route });
  // The desktop sidebar is always in the DOM in jsdom (CSS breakpoints do not apply); the drawer renders only when open.
  const mainNav = () => screen.getAllByRole("navigation", { name: "Main" })[0]!;

  it("lists only the pages the role may open, grouped under section headings", () => {
    show(makeUser("PBS_OPERATOR", 7));
    const nav = mainNav();
    expect(within(nav).getByRole("link", { name: "Hourly entry" })).toHaveAttribute("href", "/entries/enter");
    expect(within(nav).queryByRole("link", { name: "Audit log" })).not.toBeInTheDocument();
    expect(within(nav).getByRole("button", { name: "Operations" })).toHaveAttribute("aria-expanded", "true");
  });

  it("marks the current page and shows it in the top bar", () => {
    show(makeUser("SUPER_ADMIN"), "/admin/tou");
    expect(within(mainNav()).getByRole("link", { name: "TOU schedules" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("banner")).toHaveTextContent("Schedules/TOU schedules");
  });

  it("folds a section, remembers it, and reopens it when one of its pages is opened", async () => {
    show(makeUser("SUPER_ADMIN"), "/forecast");
    const toggle = within(mainNav()).getByRole("button", { name: "Master data" });
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(within(mainNav()).queryByRole("link", { name: "Zones" })).not.toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem("bpms.nav.closedSections") ?? "[]")).toEqual(["Master data"]);

    await userEvent.click(within(mainNav()).getByRole("button", { name: "Forecasting" }));   // fold the current page's own section
    expect(within(mainNav()).queryByRole("link", { name: "Models" })).not.toBeInTheDocument();
  });

  it("opens the folded section that holds the current page", () => {
    localStorage.setItem("bpms.nav.closedSections", JSON.stringify(["Master data", "System"]));
    show(makeUser("SUPER_ADMIN"), "/admin/zones");
    expect(within(mainNav()).getByRole("button", { name: "Master data" })).toHaveAttribute("aria-expanded", "true");
    expect(within(mainNav()).getByRole("button", { name: "System" })).toHaveAttribute("aria-expanded", "false");
  });

  it("collapses to an icon rail that keeps every link named, and remembers the choice", async () => {
    show(makeUser("SUPER_ADMIN"));
    await userEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeInTheDocument();
    expect(within(mainNav()).queryByRole("button", { name: "Forecasting" })).not.toBeInTheDocument();
    expect(within(mainNav()).getByRole("link", { name: "Feeders" })).toHaveAttribute("title", "Feeders");
    expect(localStorage.getItem("bpms.nav.collapsed")).toBe("1");
  });

  it("starts collapsed when that was the last choice", () => {
    localStorage.setItem("bpms.nav.collapsed", "1");
    show(makeUser("SUPER_ADMIN"));
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeInTheDocument();
  });

  it("opens the menu drawer from the top bar and closes it from its close button or by choosing a page", async () => {
    show(makeUser("SUPER_ADMIN"));
    const open = screen.getByRole("button", { name: "Open menu" });
    await userEvent.click(open);
    expect(open).toHaveAttribute("aria-expanded", "true");
    const drawer = screen.getByRole("dialog", { name: "Menu" });
    await userEvent.click(within(drawer).getAllByRole("button", { name: "Close menu" })[0]!);
    expect(screen.queryByRole("dialog", { name: "Menu" })).not.toBeInTheDocument();

    await userEvent.click(open);
    await userEvent.click(within(screen.getByRole("dialog", { name: "Menu" })).getByRole("link", { name: "Reports" }));
    expect(screen.queryByRole("dialog", { name: "Menu" })).not.toBeInTheDocument();
  });

  it("shows who is signed in, their role and data scope, and signs out", async () => {
    const logout = vi.fn().mockResolvedValue(undefined);
    renderWithProviders(<AppLayout />, { user: { ...makeUser("PBS_REPORT_VIEWER", 12), extra_pbs_ids: [3, 4] }, logout });
    expect(screen.getByText("PBS report viewer · PBS #12 + 2 granted")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Profile (pbs_report_viewer@example.test)" })).toHaveAttribute("href", "/profile");
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(logout).toHaveBeenCalled();
  });

  it("explains an account without a PBS and offers no pages", () => {
    show(makeUser("PBS_OPERATOR", null));
    expect(screen.getByText(/no PBS assigned yet/)).toBeInTheDocument();
    expect(within(mainNav()).queryAllByRole("link")).toHaveLength(0);
  });

  it("offers no pages while a temporary password must be changed", () => {
    show({ ...makeUser("SUPER_ADMIN"), must_change_password: true }, "/profile");
    expect(within(mainNav()).queryAllByRole("link")).toHaveLength(0);
  });

  it("shows Help at the bottom, after every menu group and before the user area", () => {
    show(makeUser("PBS_OPERATOR", 7), "/help");
    const help = screen.getByRole("link", { name: "Help" });
    expect(help).toHaveAttribute("href", "/help");
    expect(help).toHaveAttribute("aria-current", "page");
    expect(mainNav().contains(help)).toBe(false);                     // not a permissioned menu item
    expect(mainNav().compareDocumentPosition(help) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(help.compareDocumentPosition(screen.getByRole("button", { name: "Sign out" })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole("banner")).toHaveTextContent("Help");
  });

  it("keeps Help named and reachable by keyboard when the sidebar is collapsed", async () => {
    show(makeUser("PBS_OPERATOR", 7));
    await userEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    const help = screen.getByRole("link", { name: "Help" });
    expect(help).toHaveAttribute("title", "Help");
    help.focus();
    expect(help).toHaveFocus();
  });

  it("offers Help in the mobile drawer, which closes when it is chosen", async () => {
    show(makeUser("PBS_OPERATOR", 7));
    await userEvent.click(screen.getByRole("button", { name: "Open menu" }));
    await userEvent.click(within(screen.getByRole("dialog", { name: "Menu" })).getByRole("link", { name: "Help" }));
    expect(screen.queryByRole("dialog", { name: "Menu" })).not.toBeInTheDocument();
  });

  it("hides Help while a temporary password must be changed", () => {
    show({ ...makeUser("PBS_OPERATOR", 7), must_change_password: true }, "/profile");
    expect(screen.queryByRole("link", { name: "Help" })).not.toBeInTheDocument();
  });

  it("has no axe violations, expanded and collapsed", async () => {
    show(makeUser("SUPER_ADMIN"), "/reports");
    await expectNoA11yViolations();
    await userEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    await expectNoA11yViolations();
  });
});
