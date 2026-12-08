import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import { LIMITS } from "../../contract/generated";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { ChangePasswordCard } from "./ChangePasswordCard";

const GOOD = "n".repeat(LIMITS.passwordMinLength);

function setup(changePassword = vi.fn().mockResolvedValue(undefined)) {
  const logout = vi.fn().mockResolvedValue(undefined);
  renderWithProviders(<ChangePasswordCard />, { user: makeUser("PBS_OPERATOR"), api: fakeApi({ auth: { changePassword } }), logout });
  return { changePassword, logout };
}
const fill = async (current: string, next: string, confirm: string) => {
  await userEvent.type(screen.getByLabelText("Current password"), current);
  await userEvent.type(screen.getByLabelText("New password"), next);
  await userEvent.type(screen.getByLabelText("Repeat the new password"), confirm);
  await userEvent.click(screen.getByRole("button", { name: "Change password" }));
};

describe("ChangePasswordCard", () => {
  it("states the length rule from the contract and the consequence", () => {
    setup();
    expect(screen.getByText(new RegExp(`${LIMITS.passwordMinLength} to ${LIMITS.passwordMaxLength} characters`))).toBeInTheDocument();
    expect(screen.getByText(/signed out everywhere/)).toBeInTheDocument();
  });

  it("does not call the server for an invalid form", async () => {
    const { changePassword } = setup();
    await fill("old", "short", "different");
    expect(await screen.findByText(`Use at least ${LIMITS.passwordMinLength} characters`)).toBeInTheDocument();
    expect(screen.getByText("The two entries do not match")).toBeInTheDocument();
    expect(changePassword).not.toHaveBeenCalled();
  });

  it("sends the current and new password, clears the fields, and signs the person out", async () => {
    const { changePassword, logout } = setup();
    await fill("old-password-1", GOOD, GOOD);
    await waitFor(() => expect(changePassword).toHaveBeenCalledWith("old-password-1", GOOD));
    await waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
    expect(screen.getByLabelText("Current password")).toHaveValue("");
    expect(screen.getByLabelText("New password")).toHaveValue("");
  });

  it("shows the server's reason and does NOT sign out when the change is refused", async () => {
    const changePassword = vi.fn().mockRejectedValue(new ApiError(422, "validation_error", "The current password is incorrect"));
    const { logout } = setup(changePassword);
    await fill("wrong", GOOD, GOOD);
    expect(await screen.findByText(/current password is incorrect/)).toBeInTheDocument();
    expect(logout).not.toHaveBeenCalled();
  });

  it("passwords are never shown as text", () => {
    setup();
    for (const label of ["Current password", "New password", "Repeat the new password"]) {
      expect(screen.getByLabelText(label)).toHaveAttribute("type", "password");
    }
  });
});
