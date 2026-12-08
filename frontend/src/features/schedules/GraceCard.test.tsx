import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { GraceOverview, GraceVersion } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { GraceCard } from "./GraceCard";

const v = (o: Partial<GraceVersion>): GraceVersion => ({
  id: 1, version_no: 1, grace_minutes: 15, effective_from: "2000-01-01T00:00:00Z", reason: "Approved baseline", created_by: null,
  created_at: "2026-01-01T00:00:00Z", state: "CURRENT", cancellable: false, ...o,
});
const overview = (versions: GraceVersion[]): GraceOverview => ({
  server_time: "2026-12-04T10:00:00+06:00", minimum: 5, maximum: 60, default: 15, current: versions.find((x) => x.state === "CURRENT") as GraceVersion, versions,
});
const BASE = v({});
const SCHEDULED = v({ id: 2, version_no: 2, grace_minutes: 30, effective_from: "2026-12-20T02:00:00Z", reason: "Ops agreed", state: "SCHEDULED", cancellable: true });

function setup(role: "SUPER_ADMIN" | "PBS_ADMIN", versions = [BASE, SCHEDULED], create = vi.fn().mockResolvedValue(SCHEDULED), cancel = vi.fn().mockResolvedValue(undefined)) {
  const get = vi.fn().mockResolvedValue(overview(versions));
  renderWithProviders(<GraceCard canManage={role === "SUPER_ADMIN"} />, { user: makeUser(role), api: fakeApi({ schedules: { grace: { get, create, cancel } } }) });
  return { get, create, cancel };
}

const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("GraceCard", () => {
  it("shows the global grace in force, the approved range, and the version history", async () => {
    setup("PBS_ADMIN");
    expect(await screen.findByText(/15 minutes/)).toBeInTheDocument();
    expect(screen.getByText(/range 5 to 60 minutes/i)).toBeInTheDocument();
    expect(screen.getByText(/same for every PBS and schedule/i)).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Grace period versions" });
    expect(within(table).getByText("In force")).toBeInTheDocument();
    expect(within(table).getByText("Scheduled")).toBeInTheDocument();
    expect(within(table).getByText("Ops agreed")).toBeInTheDocument();
  });

  it("offers no change controls without schedules:manage", async () => {
    setup("PBS_ADMIN");
    await screen.findByText(/15 minutes/);
    expect(screen.queryByRole("button", { name: /schedule a change/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /cancel change/i })).not.toBeInTheDocument();
  });

  it("refuses 4 and 61 minutes before sending anything and says why", async () => {
    const { create } = setup("SUPER_ADMIN");
    await userEvent.click(await screen.findByRole("button", { name: /schedule a change/i }));
    for (const [text, message] of [["4", /at least 5/], ["61", /at most 60/]] as const) {
      fill("Grace period (minutes)", text);
      fill("Takes effect (Asia/Dhaka)", "2026-12-10T08:00");
      fill("Reason", "ops agreed");
      await userEvent.click(screen.getByRole("button", { name: "Schedule" }));
      expect(await screen.findByText(message)).toBeInTheDocument();
    }
    expect(create).not.toHaveBeenCalled();
  });

  it("refuses a time that is not in the future of the server clock", async () => {
    const { create } = setup("SUPER_ADMIN");
    await userEvent.click(await screen.findByRole("button", { name: /schedule a change/i }));
    fill("Grace period (minutes)", "20");
    fill("Takes effect (Asia/Dhaka)", "2026-12-04T09:00");
    fill("Reason", "ops agreed");
    await userEvent.click(screen.getByRole("button", { name: "Schedule" }));
    expect(await screen.findByText(/must take effect in the future/i)).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });

  it("sends exactly grace_minutes, an offset time and a trimmed reason (no PBS or schedule)", async () => {
    const { create } = setup("SUPER_ADMIN");
    await userEvent.click(await screen.findByRole("button", { name: /schedule a change/i }));
    fill("Grace period (minutes)", "5");
    fill("Takes effect (Asia/Dhaka)", "2026-12-10T08:00");
    fill("Reason", "  ops agreed  ");
    await userEvent.click(screen.getByRole("button", { name: "Schedule" }));
    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    expect(create).toHaveBeenCalledWith({ grace_minutes: 5, effective_from: "2026-12-10T08:00:00+06:00", reason: "ops agreed" });
  });

  it("shows the server's refusal and keeps the dialog open", async () => {
    const create = vi.fn().mockRejectedValue(Object.assign(new Error("conflict"), { status: 409, code: "effective_conflict", message: "A new grace version must take effect after every existing version" }));
    setup("SUPER_ADMIN", [BASE, SCHEDULED], create);
    await userEvent.click(await screen.findByRole("button", { name: /schedule a change/i }));
    fill("Grace period (minutes)", "40");
    fill("Takes effect (Asia/Dhaka)", "2026-12-10T08:00");
    fill("Reason", "ops agreed");
    await userEvent.click(screen.getByRole("button", { name: "Schedule" }));
    expect(await screen.findByText(/after every existing version/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Schedule" })).toBeInTheDocument();
  });

  it("lets a Super Admin cancel only a change that has not taken effect", async () => {
    const { cancel } = setup("SUPER_ADMIN");
    const buttons = await screen.findAllByRole("button", { name: /cancel change/i });
    expect(buttons).toHaveLength(1);                                  // the baseline row has none
    await userEvent.click(buttons[0] as HTMLElement);
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel change" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith(2));
  });
});
