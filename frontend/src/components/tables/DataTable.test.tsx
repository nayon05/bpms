import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { col, DataTable } from "./DataTable";

describe("DataTable", () => {
  it("puts the table in a named region that the keyboard can reach, so a wide table can be scrolled without a mouse", async () => {
    render(<DataTable data={[{ code: "PA" }]} columns={[col<{ code: string }>("Code", (r) => r.code)]} caption="Daily pbs report" />);
    const region = screen.getByRole("region", { name: "Daily pbs report" });
    expect(region).toContainElement(screen.getByRole("table", { name: "Daily pbs report" }));
    await userEvent.tab();
    expect(region).toHaveFocus();
  });
});
