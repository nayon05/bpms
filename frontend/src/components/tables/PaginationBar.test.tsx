import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { PaginationBar } from "./PaginationBar";

describe("PaginationBar", () => {
  it("shows the range and moves between pages", async () => {
    const onChange = vi.fn();
    render(<PaginationBar total={120} limit={25} offset={25} shown={25} onChange={onChange} />);
    expect(screen.getByText("26–50 of 120")).toBeInTheDocument();
    expect(screen.getByText("Page 2 of 5")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(onChange).toHaveBeenLastCalledWith(50);
    await userEvent.click(screen.getByRole("button", { name: "Previous" }));
    expect(onChange).toHaveBeenLastCalledWith(0);
  });

  it("disables Previous on the first page and Next on the last", () => {
    const { rerender } = render(<PaginationBar total={30} limit={25} offset={0} shown={25} onChange={() => undefined} />);
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    rerender(<PaginationBar total={30} limit={25} offset={25} shown={5} onChange={() => undefined} />);
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("says so when there are no results", () => {
    render(<PaginationBar total={0} limit={25} offset={0} shown={0} onChange={() => undefined} />);
    expect(screen.getByText("No results")).toBeInTheDocument();
  });
});
