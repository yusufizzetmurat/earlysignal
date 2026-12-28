import type { Season } from "../lib/api";
import { dayText, standing, yearOfDay } from "../lib/season";
import { checkPage, expect, fromApi, test } from "./fixtures";

test("the season counts the reports and lists those not yet in", async ({
  page,
  request,
}) => {
  const season = await fromApi<Season>(request, "/reports/season");
  const year = yearOfDay(season.as_of);
  await page.goto("/rapor-sezonu");
  for (const sentence of standing(season, year))
    await expect(page.getByText(sentence, { exact: true })).toBeVisible();
  await expect(
    page.getByRole("link", {
      name: dayText(season.period_end!, year),
      exact: true,
    }),
  ).toHaveAttribute("aria-current", "true");
  const missing = page.locator('section[aria-labelledby="not-yet-h"] ul > li');
  await expect(missing).toHaveCount(season.not_yet.items.length);
  await page.getByText("Günlük sayılar").click();
  await expect(page.locator("main tbody tr")).toHaveCount(season.by_day.length);
  await checkPage(page);
});

test("a period that has not ended has no page", async ({ page }) => {
  for (const day of ["2099-12-31", "abc"]) {
    await page.goto(`/rapor-sezonu/${day}`);
    await expect(
      page.getByRole("heading", { name: "Sayfa bulunamadı" }),
    ).toBeVisible();
  }
});
