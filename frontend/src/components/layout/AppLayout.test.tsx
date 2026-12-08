import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { AppLayout } from "./AppLayout";

const meta = (tz: string) => ({
  business_timezone: tz, allow_demand_entry: true, bulk_entry_max_items: 200,
  target_approval_require_distinct_user: false, report_default_statuses: [],
});

function setup(metaFn?: ReturnType<typeof vi.fn>) {
  renderWithProviders(<AppLayout />, { user: makeUser("SUPER_ADMIN"), api: fakeApi(metaFn ? { meta: metaFn } : {}) });
}

describe("AppLayout timezone notice", () => {
  it("warns on every screen when the server's business timezone is not the one the app displays", async () => {
    setup(vi.fn().mockResolvedValue(meta("UTC")));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The server's business timezone is UTC");
    expect(alert).toHaveTextContent("Asia/Dhaka");
  });

  it("shows nothing when the timezones agree", async () => {
    const fn = vi.fn().mockResolvedValue(meta("Asia/Dhaka"));
    setup(fn);
    await vi.waitFor(() => expect(fn).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows nothing (and no error) when the policy cannot be loaded", async () => {
    const fn = vi.fn().mockRejectedValue(new Error("down"));
    setup(fn);
    await vi.waitFor(() => expect(fn).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
