import type { ScreenerIndex, SearchPage } from "../lib/api";
import { checkPage, expect, fromApi, test } from "./fixtures";

const QUESTION = "kontrol-ortaklik";

const questions = (request: Parameters<typeof fromApi>[0]) =>
  fromApi<ScreenerIndex>(request, "/screener/questions");

test("every question shows its number of companies", async ({
  page,
  request,
}) => {
  const index = await questions(request);
  for (const days of [30, 90] as const) {
    await page.goto(`/tarayici?gun=${days}`);
    for (const q of index.items) {
      const count = days === 30 ? q.companies_30 : q.companies_90;
      await expect(
        page.getByRole("link", { name: new RegExp(`^${q.title}`) }),
      ).toHaveText(new RegExp(`${count} şirket$`));
    }
  }
  await checkPage(page);
});

test("a list has one row per company and sorts by date or ticker", async ({
  page,
  request,
}) => {
  const rows = page.locator("main ol > li");
  for (const [sort, query] of [
    ["date", ""],
    ["ticker", "&sira=kod"],
  ]) {
    const list = await fromApi<SearchPage>(
      request,
      `/screener/list?question=${QUESTION}&days=90&sort=${sort}&limit=25`,
    );
    await page.goto(`/tarayici/${QUESTION}?gun=90${query}`);
    await expect(rows).toHaveCount(list.total);
    for (const [i, item] of list.items.entries())
      await expect(rows.nth(i)).toContainText(item.company.ticker);
  }
  await checkPage(page);
});

test("an empty list says so", async ({ page, request }) => {
  const index = await questions(request);
  const empty = index.items.find((q) => !q.stateful && q.companies_90 === 0)!;
  await page.goto(`/tarayici/${empty.key}?gun=90`);
  await expect(
    page.getByText("Bu dönemde bu türde bir şey yok."),
  ).toBeVisible();
});

test("a question about a state has one address and no period", async ({
  page,
  request,
}) => {
  const state = (await questions(request)).items.find((q) => q.stateful)!;
  await page.goto(`/tarayici/${state.key}?gun=90&sira=kod`);
  await expect(page).toHaveURL(`/tarayici/${state.key}?gun=30&sira=kod`);
  await expect(page.getByRole("group", { name: "Dönem" })).toHaveCount(0);
});

test("an unknown question is a 404, unknown parameters fall back", async ({
  page,
}) => {
  const response = await page.goto("/tarayici/bilinmeyen-soru");
  expect(response?.status()).toBe(404);
  await page.goto(`/tarayici/${QUESTION}?gun=abc&sira=risk&goster=-4`);
  await expect(page.locator("#list-rule")).toContainText("Tarih sırasıyla.");
});
