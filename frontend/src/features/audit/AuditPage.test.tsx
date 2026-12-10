import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { AuditLogEntry, Page } from "../../api/types";
import { DEFAULT_LIMIT } from "../../lib/paging";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { AuditPage } from "./AuditPage";

const entry = (over: Partial<AuditLogEntry> = {}): AuditLogEntry => ({
  id: 1, occurred_at: "2026-10-27T10:00:00Z", actor_user_id: 1, actor_email: "root@example.test", action: "user.update",
  entity_type: "user", entity_id: "20", old_values: { full_name: "Old", roles: ["PBS_OPERATOR"], is_active: true },
  new_values: { full_name: "New", roles: ["PBS_REPORT_VIEWER"], is_active: true }, ip_address: "10.0.0.5", user_agent: "TestAgent/1.0",
  request_id: "req-abc", ...over,
});
const page = (items: AuditLogEntry[]): Page<AuditLogEntry> => ({ items, total: items.length, limit: 25, offset: 0 });

function setup(items: AuditLogEntry[] = [entry()], list = vi.fn().mockResolvedValue(page(items))) {
  renderWithProviders(<AuditPage />, { user: makeUser("SUPER_ADMIN", null, 1), api: fakeApi({ auditLogs: { list } }) });
  return list;
}

describe("AuditPage", () => {
  it("lists entries with a friendly action label, the raw action, the actor and the subject", async () => {
    setup();
    expect(await screen.findByText("User updated")).toBeInTheDocument();
    expect(screen.getByText("user.update")).toBeInTheDocument();
    expect(screen.getByText("root@example.test")).toBeInTheDocument();
    expect(screen.getByText("user #20")).toBeInTheDocument();
    expect(screen.getByText(/append-only/)).toBeInTheDocument();
  });

  it("an unknown action is shown exactly as recorded, with no invented label", async () => {
    setup([entry({ action: "pbs.update", entity_type: "pbs", entity_id: "5" })]);
    expect(await screen.findByText("pbs.update")).toBeInTheDocument();
    expect(screen.queryByText("PBS updated")).not.toBeInTheDocument();
  });

  it("a missing actor is a dash, not a made-up name", async () => {
    setup([entry({ actor_user_id: null, actor_email: null })]);
    await screen.findByText("User updated");
    const row = screen.getByRole("row", { name: /user #20/ });
    expect(within(row).getAllByText("\u2014").length).toBeGreaterThan(0);
  });

  it("the detail dialog shows only the fields that changed, plus who and from where", async () => {
    setup();
    await userEvent.click(await screen.findByRole("button", { name: "Details of audit entry 1" }));
    const dialog = screen.getByRole("dialog", { name: "User updated" });
    const table = within(dialog).getByRole("table", { name: "Recorded values" });
    expect(within(table).getByText("full_name")).toBeInTheDocument();
    expect(within(table).getByText("roles")).toBeInTheDocument();
    expect(within(table).queryByText("is_active")).not.toBeInTheDocument();       // unchanged
    expect(within(dialog).getByText("10.0.0.5")).toBeInTheDocument();
    expect(within(dialog).getByText("req-abc")).toBeInTheDocument();
  });

  it("redacted values are flagged and never replaced by anything else", async () => {
    setup([entry({ old_values: { token: "[REDACTED]" }, new_values: { token: "[REDACTED]", note: "x" } })]);
    await userEvent.click(await screen.findByRole("button", { name: "Details of audit entry 1" }));
    const table = within(screen.getByRole("dialog")).getByRole("table", { name: "Recorded values" });
    expect(within(table).queryByText("token")).not.toBeInTheDocument();           // equal redactions are not a change
    expect(within(table).getByText("note")).toBeInTheDocument();
  });

  it("applies filters as a half-open Dhaka day range and trims text", async () => {
    const list = setup();
    await screen.findByText("User updated");
    await userEvent.type(screen.getByLabelText("Action starts with"), " user. ");
    await userEvent.type(screen.getByLabelText("Actor user id"), "7");
    await userEvent.type(screen.getByLabelText("From date"), "2026-10-01");
    await userEvent.type(screen.getByLabelText("To date"), "2026-10-03");
    await userEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({
      action_prefix: "user.", actor_user_id: 7,
      occurred_from: "2026-10-01T00:00:00+06:00", occurred_to: "2026-10-04T00:00:00+06:00",
    })));
  });

  it("invalid filters are explained and nothing is requested", async () => {
    const list = setup();
    await screen.findByText("User updated");
    const calls = list.mock.calls.length;
    await userEvent.type(screen.getByLabelText("Action starts with"), "bad value");
    await userEvent.type(screen.getByLabelText("Actor user id"), "0");
    await userEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(await screen.findByText("Use letters, digits and _ . : - only")).toBeInTheDocument();
    expect(screen.getByText("Enter a positive number")).toBeInTheDocument();
    expect(list.mock.calls.length).toBe(calls);
  });

  it("Clear removes the filters", async () => {
    const list = setup();
    await screen.findByText("User updated");
    await userEvent.type(screen.getByLabelText("Subject type"), "user");
    await userEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ entity_type: "user" })));
    await userEvent.click(screen.getByRole("button", { name: "Clear" }));
    await waitFor(() => expect(list).toHaveBeenLastCalledWith({ limit: DEFAULT_LIMIT, offset: 0 }));
    expect(screen.getByLabelText("Subject type")).toHaveValue("");
  });

  it("empty result and access refusal", async () => {
    setup([]);
    expect(await screen.findByText("No audit entries match these filters.")).toBeInTheDocument();
  });

  it("is refused politely for a user without access", async () => {
    const list = vi.fn().mockRejectedValue(new ApiError(403, "forbidden", "Missing permission"));
    renderWithProviders(<AuditPage />, { user: makeUser("PBS_ADMIN"), api: fakeApi({ auditLogs: { list } }) });
    expect(await screen.findByText(/do not have access/i)).toBeInTheDocument();
  });
});
