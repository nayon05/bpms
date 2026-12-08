import { expect } from "vitest";
import { axe } from "vitest-axe";

/**
 * Runs axe-core on a rendered screen and fails with the violations listed.
 *
 * jsdom cannot compute colours or layout, so `color-contrast` is switched off (check contrast in a real browser: the Playwright
 * flows in e2e/ are the place). `region` is off because individual screens are rendered without the page's landmarks; the app shell
 * is audited as a whole in e2e. Everything else runs: accessible names, labels, roles, ARIA validity, duplicate ids, table structure.
 */
export async function expectNoA11yViolations(root: Element = document.body): Promise<void> {
  const results = await axe(root, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } });
  // vitest-axe registers this matcher at runtime (test-setup); its type augmentation is not picked up by tsc, so call it through a narrow type.
  (expect(results) as unknown as { toHaveNoViolations(): void }).toHaveNoViolations();
}
