import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { SessionInfo } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { SessionsCard } from "./SessionsCard";

const CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36";
const FIREFOX = "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0";
const session = (id: string, ua: string, last: string): SessionInfo => ({
  id, signed_in_at: "2026-11-20T04:00:00Z", last_active_at: last, expires_at: "2026-12-20T04:00:00Z", ip_address: "10.1.1.5", user_agent: ua,
});
const LIST = [session("s-old", FIREFOX, "2026-11-25T04:00:00Z"), session("s-here", CHROME, "2026-11-26T04:00:00Z")];

function setup(over: Record<string, unknown> = {}) {
  const auth = {
    sessions: vi.fn().mockResolvedValue(LIST),
    currentSessionId: vi.fn().mockResolvedValue("s-here"),
    revokeSession: vi.fn().mockResolvedValue(undefined),
    revokeOtherSessions: vi.fn().mockResolvedValue({ revoked: 1 }),
    ...over,
  };
  const logout = vi.fn().mockResolvedValue(undefined);
  renderWithProviders(<SessionsCard />, { user: makeUser("PBS_OPERATOR"), api: fakeApi({ auth }), logout });
  return { auth, logout };
}

describe("SessionsCard", () => {
  it("lists the devices, this one first and labelled", async () => {
    setup();
    const list = await screen.findByRole("list", { name: "Signed-in devices" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Chrome on Windows");
    expect(items[0]).toHaveTextContent("This device");
    expect(items[1]).toHaveTextContent("Firefox on Linux");
  });

  it("signs another device out after confirmation, without signing this browser out", async () => {
    const { auth, logout } = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Sign out Firefox on Linux" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Sign out" }));
    await vi.waitFor(() => expect(auth.revokeSession).toHaveBeenCalledWith("s-old"));
    expect(logout).not.toHaveBeenCalled();
  });

  it("ending this device's own session also signs the browser out locally", async () => {
    const { auth, logout } = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Sign out Chrome on Windows (this device)" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Sign out" }));
    await vi.waitFor(() => expect(auth.revokeSession).toHaveBeenCalledWith("s-here"));
    await vi.waitFor(() => expect(logout).toHaveBeenCalled());
  });

  it("offers 'sign out all other devices' only when there are others, and calls it after confirmation", async () => {
    const { auth } = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Sign out all other devices" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Sign out others" }));
    await vi.waitFor(() => expect(auth.revokeOtherSessions).toHaveBeenCalledTimes(1));
  });

  it("does not offer it when this is the only device", async () => {
    setup({ sessions: vi.fn().mockResolvedValue([LIST[1]]) });
    await screen.findByRole("list", { name: "Signed-in devices" });
    expect(screen.queryByRole("button", { name: "Sign out all other devices" })).not.toBeInTheDocument();
  });

  it("shows an error state, not an empty list, when the sessions cannot be loaded", async () => {
    setup({ sessions: vi.fn().mockRejectedValue(new Error("boom")) });
    expect(await screen.findByText("Something went wrong")).toBeInTheDocument();
  });
});
