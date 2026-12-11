import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { CurrentUser } from "../../lib/permissions";
import { makeUser, type RoleName } from "../../lib/testing";
import { renderWithProviders } from "../../test-utils";
import { UserProfile } from "./UserProfile";

const shown = (user: CurrentUser) => {
  renderWithProviders(<UserProfile />, { user });
  return screen.getByText((_t, el) => el?.tagName === "P" && el.textContent?.includes(" · ") === true).textContent;
};

describe("UserProfile organization label", () => {
  it.each(["PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"] as RoleName[])("%s sees the PBS name, not its id", (role) => {
    const text = shown({ ...makeUser(role, 12), pbs_name: "Dhaka PBS-1" });
    expect(text).toMatch(/· Dhaka PBS-1$/);
    expect(text).not.toContain("#12");
  });

  it.each(["REB_ADMIN", "REB_OPERATOR", "REB_REPORT_VIEWER"] as RoleName[])("%s sees BREB", (role) => {
    const user: CurrentUser = { ...makeUser(role, null), scope: role === "REB_REPORT_VIEWER" ? "GRANTED" : "ALL", extra_pbs_ids: [3, 4] };
    expect(shown(user)).toMatch(/· BREB$/);
  });

  it("SUPER_ADMIN keeps the existing label", () => {
    expect(shown(makeUser("SUPER_ADMIN"))).toMatch(/· All PBS$/);
  });

  it("a PBS user keeps the old label when the server sends no name (older server)", () => {
    expect(shown(makeUser("PBS_OPERATOR", 12))).toMatch(/· PBS #12$/);
  });
});
