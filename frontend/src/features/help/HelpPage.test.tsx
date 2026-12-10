import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { HelpManual } from "../../api/types";
import { ApiError } from "../../api/http";
import { makeUser } from "../../lib/testing";
import { expectNoA11yViolations } from "../../test-a11y";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { HelpPage } from "./HelpPage";

const t = (text: string) => ({ kind: "text" as const, text });
const MANUAL: HelpManual = {
  reason: null,
  manual: {
    role: "PBS_OPERATOR",
    title: "PBS Operator manual",
    description: [{ kind: "paragraph", spans: [t("This manual is for the "), { kind: "strong", text: "PBS operator" }, t(" role.")] }],
    sections: [
      {
        id: "hourly-entry", title: "Hourly entry", level: 2, route: "/entries/enter",
        blocks: [{ kind: "paragraph", spans: [t("Use "), { kind: "link", text: "Hourly entry", href: "/entries/enter" }, t(" daily.")] }],
      },
      {
        id: "importing-a-csv-file", title: "Importing a CSV file", level: 3, route: null,
        blocks: [{ kind: "list", ordered: true, items: [[t("Select "), { kind: "strong", text: "Import CSV" }], [t("Download the template")]] }],
      },
      {
        id: "statuses", title: "Entry statuses", level: 2, route: null,
        blocks: [
          { kind: "table", header: [[t("Status")], [t("Meaning")]], rows: [[[t("DRAFT")], [t("Saved, not submitted")]]] },
          { kind: "note", spans: [t("Ask your "), { kind: "link", text: "audit team", href: "/admin/audit" }, t(".")] },
        ],
      },
    ],
  },
};

function show(manualFn = vi.fn().mockResolvedValue(MANUAL), user = makeUser("PBS_OPERATOR", 7)) {
  renderWithProviders(<HelpPage />, { user, route: "/help", api: fakeApi({ help: { manual: manualFn } }) });
  return manualFn;
}

describe("HelpPage", () => {
  it("asks the server for the caller's own manual, without naming a role", async () => {
    const fn = show();
    await screen.findByRole("heading", { level: 1, name: "PBS Operator manual" });
    expect(fn).toHaveBeenCalledWith();
    expect(screen.getByText("User manual · PBS operator")).toBeInTheDocument();
  });

  it("shows a table of contents that links to every section, and the sections with their headings", async () => {
    show();
    const toc = await screen.findByRole("navigation", { name: "Contents" });
    const links = within(toc).getAllByRole("link");
    expect(links.map((l) => l.getAttribute("href"))).toEqual(["#help-hourly-entry", "#help-importing-a-csv-file", "#help-statuses"]);
    expect(screen.getByRole("heading", { level: 2, name: "Hourly entry" }).closest("section")).toHaveAttribute("id", "help-hourly-entry");
    expect(screen.getByRole("heading", { level: 3, name: "Importing a CSV file" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Meaning" })).toBeInTheDocument();
    expect(screen.getByText("Import CSV").tagName).toBe("STRONG");
  });

  it("makes links clickable only for pages the user may open", async () => {
    show();
    await screen.findByRole("heading", { level: 1 });
    const article = screen.getByRole("article");
    expect(within(article).getByRole("link", { name: "Hourly entry" })).toHaveAttribute("href", "/entries/enter");
    expect(within(article).getByRole("link", { name: /^Open page\s?: Hourly entry$/ })).toHaveAttribute("href", "/entries/enter");
    expect(within(article).queryByRole("link", { name: "audit team" })).not.toBeInTheDocument();
    expect(within(article).getByText("audit team")).toBeInTheDocument();
  });

  it("searches only within the manual it received, keeping a matching subsection's parent", async () => {
    show();
    await screen.findByRole("heading", { level: 1 });
    await userEvent.type(screen.getByRole("searchbox", { name: "Search this manual" }), "template");
    expect(screen.getByRole("status")).toHaveTextContent("2 of 3 sections match.");
    expect(screen.queryByRole("heading", { name: "Entry statuses" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Importing a CSV file" })).toBeInTheDocument();

    await userEvent.clear(screen.getByRole("searchbox", { name: "Search this manual" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search this manual" }), "nonexistent words");
    expect(screen.getByRole("status")).toHaveTextContent("No section matches");
    expect(screen.getByText(/Nothing matches your search/)).toBeInTheDocument();
  });

  it("offers a way back to the user's landing page", async () => {
    show();
    expect(await screen.findByRole("link", { name: "← Back to dashboard" })).toHaveAttribute("href", "/forecast");
  });

  it.each([
    ["not_available", /not available yet/],
    ["no_single_role", /does not have exactly one recognised role/],
  ] as const)("shows a safe fallback when there is no manual (%s)", async (reason, text) => {
    show(vi.fn().mockResolvedValue({ manual: null, reason }));
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Help" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Contents" })).not.toBeInTheDocument();
  });

  it("shows the no-access state when the server refuses", async () => {
    show(vi.fn().mockRejectedValue(new ApiError(403, "password_change_required", "Change your password")));
    expect(await screen.findByText("You do not have access to this information")).toBeInTheDocument();
  });

  it("has no axe violations, with the manual and while searching", async () => {
    show();
    await screen.findByRole("heading", { level: 1 });
    await expectNoA11yViolations();
    await userEvent.type(screen.getByRole("searchbox", { name: "Search this manual" }), "draft");
    await expectNoA11yViolations();
  });
});
