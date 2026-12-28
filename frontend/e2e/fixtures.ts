import AxeBuilder from "@axe-core/playwright";
import {
  test as base,
  expect,
  type APIRequestContext,
  type Page,
} from "@playwright/test";
import { DISCLAIMER } from "../lib/copy";

const API = `http://127.0.0.1:${process.env.E2E_API_PORT ?? 8001}/api/v1`;

export async function fromApi<T>(
  request: APIRequestContext,
  path: string,
): Promise<T> {
  const response = await request.get(`${API}${path}`);
  expect(response.ok(), path).toBe(true);
  return (await response.json()) as T;
}

/** Fails a test on any console error or uncaught page error. */
export const test = base.extend<{ consoleErrors: void }>({
  consoleErrors: [
    async ({ page }, provide) => {
      const errors: string[] = [];
      page.on("console", (message) => {
        const expected = message.text().includes("status of 404");
        if (message.type() === "error" && !expected)
          errors.push(message.text());
      });
      page.on("pageerror", (error) => errors.push(error.message));
      await provide();
      expect(errors, "console errors").toEqual([]);
    },
    { auto: true },
  ],
});
export { expect };

/** The disclaimer, no sideways scroll and no serious accessibility violation. */
export async function checkPage(page: Page): Promise<void> {
  await expect(page.getByText(DISCLAIMER)).toBeVisible();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow, "horizontal overflow").toBeLessThanOrEqual(1);
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa"])
    .analyze();
  const serious = violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id}: ${v.nodes[0].target.join(" ")}`);
  expect(serious, "accessibility violations").toEqual([]);
}
