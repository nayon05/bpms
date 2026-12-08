import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import { renderWithProviders } from "../../test-utils";
import { LoginPage } from "./LoginPage";

describe("LoginPage", () => {
  it("validates before calling the server", async () => {
    const login = vi.fn();
    renderWithProviders(<LoginPage />, { login });
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Enter your email")).toBeInTheDocument();
    expect(screen.getByText("Enter your password")).toBeInTheDocument();
    expect(login).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Email")).toHaveAttribute("aria-invalid", "true");
  });

  it("submits the credentials", async () => {
    const login = vi.fn().mockResolvedValue(undefined);
    renderWithProviders(<LoginPage />, { login });
    await userEvent.type(screen.getByLabelText("Email"), "op@example.test");
    await userEvent.type(screen.getByLabelText("Password"), "a long enough password");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(login).toHaveBeenCalledWith("op@example.test", "a long enough password");
  });

  it("shows the server's message when sign-in fails (same text for every failure cause)", async () => {
    const login = vi.fn().mockRejectedValue(new ApiError(401, "unauthorized", "Invalid credentials"));
    renderWithProviders(<LoginPage />, { login });
    await userEvent.type(screen.getByLabelText("Email"), "op@example.test");
    await userEvent.type(screen.getByLabelText("Password"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid credentials");
  });

  it("shows rate limiting from the server", async () => {
    const login = vi.fn().mockRejectedValue(new ApiError(429, "rate_limited", "Too many attempts; try again later"));
    renderWithProviders(<LoginPage />, { login });
    await userEvent.type(screen.getByLabelText("Email"), "op@example.test");
    await userEvent.type(screen.getByLabelText("Password"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many attempts");
  });
});
