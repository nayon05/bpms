import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TemporaryPasswordDialog } from "./TemporaryPasswordDialog";

const revealed = { email: "a@example.test", password: "Temp-Pass-123456", reason: "created" as const };
afterEach(() => { vi.restoreAllMocks(); });

describe("TemporaryPasswordDialog", () => {
  it("renders nothing, including no password, while closed", () => {
    render(<TemporaryPasswordDialog revealed={null} onClose={() => undefined} />);
    expect(screen.queryByText("Temp-Pass-123456")).not.toBeInTheDocument();
  });

  it("shows the password with a clear warning that it appears only once", () => {
    render(<TemporaryPasswordDialog revealed={revealed} onClose={() => undefined} />);
    expect(screen.getByTestId("temporary-password")).toHaveTextContent("Temp-Pass-123456");
    expect(screen.getByText(/shown only now/)).toBeInTheDocument();
  });

  it("copies to the clipboard and says so", async () => {
    const user = userEvent.setup();                       // installs a clipboard stub we can spy on
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue(undefined);
    render(<TemporaryPasswordDialog revealed={revealed} onClose={() => undefined} />);
    await user.click(screen.getByRole("button", { name: "Copy password" }));
    expect(writeText).toHaveBeenCalledWith("Temp-Pass-123456");
    expect(await screen.findByText("Copied to the clipboard.")).toBeInTheDocument();
  });

  it("does not claim success when the clipboard is unavailable", async () => {
    const user = userEvent.setup();
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("denied"));
    render(<TemporaryPasswordDialog revealed={revealed} onClose={() => undefined} />);
    await user.click(screen.getByRole("button", { name: "Copy password" }));
    expect(await screen.findByText(/Could not copy automatically/)).toBeInTheDocument();
    expect(screen.queryByText("Copied to the clipboard.")).not.toBeInTheDocument();
  });

  it("closing hands control back and the reset variant explains the sign-out", async () => {
    const onClose = vi.fn();
    render(<TemporaryPasswordDialog revealed={{ ...revealed, reason: "reset" }} onClose={onClose} />);
    expect(screen.getByRole("dialog", { name: "Password reset" })).toBeInTheDocument();
    expect(screen.getByText(/sessions were ended/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "I have saved it" }));
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  });
});
