import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ConfirmDialog } from "./ConfirmDialog";

const base = { open: true, title: "Reject model", message: "This cannot be undone.", onCancel: () => undefined };

describe("ConfirmDialog", () => {
  it("confirms immediately when no reason is required", async () => {
    const onConfirm = vi.fn();
    render(<ConfirmDialog {...base} confirmLabel="Delete" onConfirm={onConfirm} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onConfirm).toHaveBeenCalledWith(undefined);
  });

  it("keeps the confirm button disabled until the reason is long enough, then sends it trimmed", async () => {
    const onConfirm = vi.fn();
    render(<ConfirmDialog {...base} requireReason minReasonLength={5} confirmLabel="Reject" onConfirm={onConfirm} />);
    const confirm = screen.getByRole("button", { name: "Reject" });
    expect(confirm).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Reason"), "  no ");
    expect(confirm).toBeDisabled();                         // 'no' after trimming is too short
    await userEvent.type(screen.getByLabelText("Reason"), "t better");
    expect(confirm).toBeEnabled();
    await userEvent.click(confirm);
    expect(onConfirm).toHaveBeenCalledWith("no t better");
  });

  it("shows server errors and blocks double submission while pending", () => {
    render(<ConfirmDialog {...base} pending error="Only CANDIDATE models can be rejected" onConfirm={() => undefined} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Only CANDIDATE models can be rejected");
    expect(screen.getByRole("button", { name: "Working…" })).toBeDisabled();
  });
});
