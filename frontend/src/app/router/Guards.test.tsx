import { screen } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { makeUser } from "../../lib/testing";
import { renderWithProviders } from "../../test-utils";
import { RequireAuth } from "./Guards";

const pages = (
  <Routes>
    <Route path="/login" element={<p>login page</p>} />
    <Route path="/profile" element={<RequireAuth><p>profile page</p></RequireAuth>} />
    <Route path="/entries/enter" element={<RequireAuth><p>entry page</p></RequireAuth>} />
  </Routes>
);

describe("RequireAuth", () => {
  it("sends an anonymous visitor to the sign-in page", () => {
    renderWithProviders(pages, { user: null, route: "/entries/enter" });
    expect(screen.getByText("login page")).toBeInTheDocument();
  });

  it("lets a signed-in person through", () => {
    renderWithProviders(pages, { user: makeUser("PBS_OPERATOR"), route: "/entries/enter" });
    expect(screen.getByText("entry page")).toBeInTheDocument();
  });

  it("sends a person who holds a temporary password to the profile page, wherever they went", () => {
    renderWithProviders(pages, { user: { ...makeUser("PBS_OPERATOR"), must_change_password: true }, route: "/entries/enter" });
    expect(screen.getByText("profile page")).toBeInTheDocument();
    expect(screen.queryByText("entry page")).not.toBeInTheDocument();
  });

  it("does not redirect in a loop once they are on the profile page", () => {
    renderWithProviders(pages, { user: { ...makeUser("SUPER_ADMIN"), must_change_password: true }, route: "/profile" });
    expect(screen.getByText("profile page")).toBeInTheDocument();
  });
});
