import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeUser } from "../../lib/testing";
import { expectNoA11yViolations } from "../../test-a11y";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { AppLayout } from "./AppLayout";
import { NotificationMenu } from "./NotificationMenu";

const page = <T,>(total: number, items: T[] = []) => ({ items, total, limit: 1, offset: 0 });

function api(over: { entries?: number; flags?: number; alerts?: { code: string; severity: string; message: string }[] } = {}) {
  const fns = {
    entries: vi.fn().mockResolvedValue(page(over.entries ?? 0)),
    anomalies: vi.fn().mockResolvedValue(page(over.flags ?? 0, over.flags ? [{ id: 5, created_at: "2026-12-11T04:00:00Z" }] : [])),
    status: vi.fn().mockResolvedValue({ as_of: "2026-12-11T05:00:00Z", alerts: over.alerts ?? [] }),
  };
  return {
    fns,
    api: fakeApi({ entries: { list: fns.entries }, anomalies: { list: fns.anomalies }, forecasting: { status: fns.status } }),
  };
}

function Where() { const l = useLocation(); return <p data-testid="where">{l.pathname}{l.search}</p>; }

function show(role: Parameters<typeof makeUser>[0], over: Parameters<typeof api>[0] = {}) {
  const a = api(over);
  renderWithProviders(<><NotificationMenu /><Routes><Route path="*" element={<Where />} /></Routes></>, { user: makeUser(role, 7), api: a.api });
  return a.fns;
}

describe("NotificationMenu", () => {
  beforeEach(() => localStorage.clear());

  it("asks the server only for what the account may see, scoped like the pages it links to", async () => {
    const fns = show("SUPER_ADMIN", { entries: 3 });
    await screen.findByRole("button", { name: "Notifications, 1 unread" });
    expect(fns.entries).toHaveBeenCalledWith(expect.objectContaining({ status: "SUBMITTED", limit: 1 }));
    expect(fns.anomalies).toHaveBeenCalledWith(expect.objectContaining({ status: "OPEN", limit: 1 }));
    expect(fns.status).toHaveBeenCalled();
  });

  it("makes no calls for a report viewer without review or pipeline permissions", async () => {
    const fns = show("PBS_REPORT_VIEWER");
    await userEvent.click(screen.getByRole("button", { name: "Notifications" }));
    expect(screen.getByText("You're all caught up.")).toBeInTheDocument();
    expect(fns.entries).not.toHaveBeenCalled();
    expect(fns.status).not.toHaveBeenCalled();
  });

  it("lists notifications with an unread badge, most severe first, and opens the linked page", async () => {
    show("SUPER_ADMIN", { entries: 2, flags: 4, alerts: [{ code: "NO_WORKER", severity: "critical", message: "No worker has been seen for 2 h." }] });
    const bell = await screen.findByRole("button", { name: "Notifications, 3 unread" });
    expect(bell).toHaveTextContent("3");
    await userEvent.click(bell);
    const panel = screen.getByRole("region", { name: "Notifications" });
    const links = within(panel).getAllByRole("link");
    expect(links.map((l) => l.getAttribute("href"))).toEqual(["/forecasting/status", "/anomalies", "/entries/review?status=SUBMITTED"]);
    expect(links[1]).toHaveTextContent("4 data flags need a review decision.");
    expect(links[2]).toHaveTextContent("(unread)");

    await userEvent.click(links[2]!);
    expect(screen.getByTestId("where")).toHaveTextContent("/entries/review?status=SUBMITTED");
    expect(screen.queryByRole("region", { name: "Notifications" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Notifications, 2 unread" })).toBeInTheDocument();
  });

  it("marks everything read, and remembers it for this account", async () => {
    show("SUPER_ADMIN", { flags: 1 });
    await userEvent.click(await screen.findByRole("button", { name: "Notifications, 1 unread" }));
    await userEvent.click(screen.getByRole("button", { name: "Mark all as read" }));
    expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem("bpms.notifications.read.1") ?? "{}")).toEqual({ "anomalies.open": "1:5" });
  });

  it("closes on Escape and returns focus to the bell", async () => {
    show("SUPER_ADMIN");
    const bell = screen.getByRole("button", { name: "Notifications" });
    await userEvent.click(bell);
    expect(bell).toHaveAttribute("aria-expanded", "true");
    await userEvent.keyboard("{Escape}");
    expect(bell).toHaveAttribute("aria-expanded", "false");
    expect(bell).toHaveFocus();
  });

  it("says so when a source fails, without inventing anything", async () => {
    const a = api({ entries: 2 });
    a.fns.anomalies.mockRejectedValue(new Error("down"));
    renderWithProviders(<NotificationMenu />, { user: makeUser("SUPER_ADMIN"), api: a.api });
    await userEvent.click(await screen.findByRole("button", { name: "Notifications, 1 unread" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Some notifications could not be loaded");
    expect(within(screen.getByRole("region", { name: "Notifications" })).getAllByRole("link")).toHaveLength(1);
  });

  it("has no axe violations when open", async () => {
    show("SUPER_ADMIN", { entries: 1 });
    await userEvent.click(await screen.findByRole("button", { name: "Notifications, 1 unread" }));
    await expectNoA11yViolations();
  });
});

describe("Top bar", () => {
  beforeEach(() => localStorage.clear());

  it("holds the icon-only collapse control, the bell and the user profile, in that order; the sidebar holds none of them", async () => {
    const { api: a } = api();
    renderWithProviders(<AppLayout />, { user: makeUser("SUPER_ADMIN"), api: a });
    const bar = screen.getByRole("banner");
    const collapse = within(bar).getByRole("button", { name: "Collapse sidebar" });
    expect(collapse).toHaveTextContent("");
    const bell = within(bar).getByRole("button", { name: /^Notifications/ });
    const profile = within(bar).getByRole("link", { name: "Profile (super_admin@example.test)" });
    const signOut = within(bar).getByRole("button", { name: "Sign out" });
    const follows = (a: Node, b: Node) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
    expect(follows(collapse, bell) && follows(bell, profile) && follows(profile, signOut)).toBe(true);

    const sidebar = screen.getAllByRole("complementary")[0]!;
    expect(within(sidebar).queryByRole("button", { name: /sidebar|Sign out/ })).not.toBeInTheDocument();
    expect(within(sidebar).queryByRole("link", { name: /^Profile/ })).not.toBeInTheDocument();

    await userEvent.click(collapse);
    expect(within(bar).getByRole("button", { name: "Expand sidebar" })).toHaveTextContent("");
  });

  it("shows no bell while a temporary password must be changed, but keeps Sign out", () => {
    renderWithProviders(<AppLayout />, { user: { ...makeUser("SUPER_ADMIN"), must_change_password: true }, route: "/profile" });
    const bar = screen.getByRole("banner");
    expect(within(bar).queryByRole("button", { name: /^Notifications/ })).not.toBeInTheDocument();
    expect(within(bar).getByRole("button", { name: "Sign out" })).toBeInTheDocument();
  });
});
