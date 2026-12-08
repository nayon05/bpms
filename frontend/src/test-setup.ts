import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, expect } from "vitest";
import "vitest-axe/extend-expect";
import * as axeMatchers from "vitest-axe/matchers";

expect.extend(axeMatchers);   // adds toHaveNoViolations() (see src/test-a11y.ts)

// vitest.config has no `globals: true`, so Testing Library cannot register its automatic cleanup:
// without this, every test's DOM stays mounted and later queries find duplicates.
afterEach(() => cleanup());

// jsdom does not implement <dialog>.showModal()/close(): emulate the parts the app relies on.
if (typeof HTMLDialogElement !== "undefined") {
  HTMLDialogElement.prototype.showModal ??= function showModal(this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function close(this: HTMLDialogElement) {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
}
