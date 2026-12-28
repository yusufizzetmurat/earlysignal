import type { MarketTop, MarketWeekly } from "../lib/api";
import { checkPage, expect, fromApi, test } from "./fixtures";

test("the home page lists the newest developments in the API's order", async ({
  page,
  request,
}) => {
  const top = await fromApi<MarketTop>(request, "/market/top?days=7&limit=5");
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    /^KAP'ta .+ arasında ne oldu\?$/,
  );
  await expect(page.locator("#as-of")).toHaveText(/itibarıyla\.$/);
  const rows = page.locator('section[aria-labelledby="top-h"] ol > li');
  await expect(rows).toHaveCount(top.items.length);
  for (const [i, item] of top.items.entries())
    await expect(rows.nth(i)).toContainText(item.company.ticker);
  await checkPage(page);
});

test("the week is compared with a typical week", async ({ page, request }) => {
  const weekly = await fromApi<MarketWeekly>(
    request,
    "/market/weekly?weeks=13",
  );
  const week = weekly.weeks.at(-1)!;
  await page.goto("/");
  const numbers = page.locator('section[aria-labelledby="numbers-h"]');
  await expect(numbers).toContainText(
    `${week.files} gelişme, ${week.links} açıklama.`,
  );
  await expect(numbers).toContainText(
    `tipik hafta ${Math.round(weekly.files_baseline)} gelişmeydi.`,
  );
});

test("an event family narrows the list and stays in the address", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Yönetim", exact: true }).click();
  await expect(page).toHaveURL(/aile=leadership/);
  await expect(
    page.getByRole("link", { name: "Yönetim", exact: true }),
  ).toHaveAttribute("aria-current", "true");
});

test("the method page explains the rules", async ({ page }) => {
  await page.goto("/yontem");
  await expect(
    page.getByRole("heading", { level: 1, name: "Yöntem" }),
  ).toBeVisible();
  await expect(page.locator("#kapsam")).toBeVisible();
  await checkPage(page);
});

test("unknown addresses say so", async ({ page }) => {
  for (const path of ["/bu/sayfa/yok", "/ZZZZ9"]) {
    await page.goto(path);
    await expect(
      page.getByRole("heading", { name: "Sayfa bulunamadı" }),
    ).toBeVisible();
  }
});
