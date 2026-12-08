import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { ProfilePage } from "./ProfilePage";

const api = () => fakeApi({ auth: { changePassword: vi.fn(), sessions: vi.fn().mockResolvedValue([]), currentSessionId: vi.fn().mockResolvedValue(null) } });

describe("ProfilePage", () => {
  it("explains why nothing else works while a temporary password is pending", () => {
    renderWithProviders(<ProfilePage />, { user: { ...makeUser("PBS_OPERATOR"), must_change_password: true }, api: api() });
    expect(screen.getByText("Change your temporary password to continue")).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Change password" })).toBeInTheDocument();
  });

  it("shows no such notice for an ordinary account", () => {
    renderWithProviders(<ProfilePage />, { user: makeUser("PBS_OPERATOR"), api: api() });
    expect(screen.queryByText("Change your temporary password to continue")).not.toBeInTheDocument();
  });
});
