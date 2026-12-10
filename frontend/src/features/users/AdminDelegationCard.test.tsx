import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { AdminDelegationCard } from "./AdminDelegationCard";

const ROLES = ["PBS_OPERATOR", "PBS_REPORT_VIEWER"];
const ACTIONS = ["CREATE", "EDIT", "DEACTIVATE", "RESET_PASSWORD", "UNLOCK"];
const ALL = ROLES.flatMap((role) => ACTIONS.map((action) => ({ role, action })));
const v = (no: number, grants = ALL, current = true) => ({
  id: no, version_no: no, grants, effective_from: "2026-12-09T04:00:00Z", reason: no === 1 ? "Baseline" : "board decision",
  created_by: no === 1 ? null : 1, current,
});

function setup(overview = vi.fn().mockResolvedValue({ roles: ROLES, actions: ACTIONS, current: v(1), versions: [v(1)] }),
  change = vi.fn().mockResolvedValue(v(2))) {
  renderWithProviders(<AdminDelegationCard />, { user: makeUser("SUPER_ADMIN", null), api: fakeApi({ adminDelegation: { overview, change, current: vi.fn() } }) });
  return { overview, change };
}

describe("AdminDelegationCard", () => {
  it("shows the matrix in force and the history", async () => {
    setup();
    expect(await screen.findByRole("checkbox", { name: "Pbs operator: Create" })).toBeChecked();
    expect(screen.getAllByRole("checkbox")).toHaveLength(10);
    expect(screen.getByRole("table", { name: "Delegation history" })).toBeInTheDocument();
    expect(screen.getByText("1 (in force)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save new version" })).toBeDisabled();
  });

  it("sends the complete new matrix with a reason, and refuses without one", async () => {
    const { change } = setup();
    await userEvent.click(await screen.findByRole("checkbox", { name: "Pbs report viewer: Reset password" }));
    expect(screen.getByText(/Removes 1/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save new version" }));
    expect(await screen.findByText(/at least 3 characters/)).toBeInTheDocument();
    expect(change).not.toHaveBeenCalled();
    await userEvent.type(screen.getByLabelText("Reason for the change"), "board decision");
    await userEvent.click(screen.getByRole("button", { name: "Save new version" }));
    await waitFor(() => expect(change).toHaveBeenCalledTimes(1));
    const body = change.mock.calls[0]?.[0] as { reason: string; grants: unknown[] };
    expect(body.reason).toBe("board decision");
    expect(body.grants).toHaveLength(9);
    expect(body.grants).not.toContainEqual({ role: "PBS_REPORT_VIEWER", action: "RESET_PASSWORD" });
  });

  it("undo restores the version in force", async () => {
    setup();
    const box = await screen.findByRole("checkbox", { name: "Pbs operator: Unlock" });
    await userEvent.click(box);
    expect(box).not.toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Undo changes" }));
    expect(box).toBeChecked();
  });

  it("shows the server's refusal and the load error", async () => {
    setup(undefined, vi.fn().mockRejectedValue(new ApiError(409, "nothing_to_change", "This is already the delegation in force")));
    await userEvent.click(await screen.findByRole("checkbox", { name: "Pbs operator: Create" }));
    await userEvent.type(screen.getByLabelText("Reason for the change"), "board decision");
    await userEvent.click(screen.getByRole("button", { name: "Save new version" }));
    expect(await screen.findByText("This is already the delegation in force")).toBeInTheDocument();
  });
});

describe("AdminDelegationCard load failure", () => {
  it("shows an error when the overview cannot be loaded", async () => {
    setup(vi.fn().mockRejectedValue(new ApiError(403, "forbidden", "Missing permission")));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});
