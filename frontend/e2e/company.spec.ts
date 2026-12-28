import type { Radar, Trades } from "../lib/api";
import { checkPage, expect, fromApi, test } from "./fixtures";

const COMPANY = "DM01";

test("search opens a company from the keyboard", async ({ page }) => {
  await page.goto("/yontem");
  const search = page.getByRole("combobox", { name: "Şirket ara" });
  await search.fill("akçalı");
  await expect(page.getByRole("option")).toHaveCount(1);
  await search.press("ArrowDown");
  await search.press("Enter");
  await expect(page).toHaveURL(new RegExp(`/${COMPANY}$`));
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(COMPANY);
});

test("the summary shows the latest event, the status card and prices", async ({
  page,
}) => {
  await page.goto(`/${COMPANY}`);
  await expect(page.locator("#main-h")).toBeInViewport();
  await expect(page.getByText(/itibarıyla/)).toHaveCount(1);
  const card = page.getByRole("region", { name: "Durum özeti" });
  await expect(card.locator("dt")).toHaveText([
    "Borsa tedbiri",
    "Denetçi görüşü",
    "Son rapor",
    "Gelişmeler",
  ]);
  await expect(page.locator("figure")).toContainText("BIST 100");
  await checkPage(page);
});

for (const [path, heading] of [
  ["olaylar", "Gelişmeler"],
  ["raporlar", "Rapor karşılaştırmaları"],
  ["islemler", "Pay işlemleri"],
  ["aciklamalar", "Tüm açıklamalar"],
])
  test(`the ${path} tab loads and names its day once`, async ({ page }) => {
    await page.goto(`/${COMPANY}/${path}`);
    await expect(
      page.getByRole("heading", { level: 2, name: heading }),
    ).toBeVisible();
    await expect(page.getByText(/itibarıyla/)).toHaveCount(1);
    await checkPage(page);
  });

test("a development opens to its steps, and a step to the filing", async ({
  page,
  request,
}) => {
  const radar = await fromApi<Radar>(request, `/companies/${COMPANY}/events`);
  const file = radar.files.find((f) => !f.recurring_type && f.count > 2)!;
  await page.goto(`/${COMPANY}/olaylar?dosya=${file.file_id}`);
  const steps = page.locator(`[id="dosya-${file.file_id}"] ol > li`);
  await expect(steps).toHaveCount(file.count);
  await steps.nth(1).getByRole("link").click();
  await expect(page).toHaveURL(
    `/${COMPANY}/aciklama/${file.disclosure_ids[1]}`,
  );
  const article = page.locator("article");
  await expect(
    article.getByText(new RegExp(`^${file.count} adımın 2'ncisi, `)),
  ).toBeVisible();
  await expect(article.getByText("Önceki adım:")).toBeVisible();
  await expect(
    article.getByRole("link", { name: "KAP'ta oku" }).first(),
  ).toHaveAttribute("href", /kap\.org\.tr/);
  await checkPage(page);
});

test("the reports tab says what is new, and why a report is not compared", async ({
  page,
}) => {
  await page.goto(`/${COMPANY}/raporlar`);
  await expect(page.getByText(/^Karşılaştırıldığı rapor: /)).toBeVisible();
  await expect(
    page.getByText(/^Bir önceki raporda \d+ cümlenin \d+ tanesi yeniydi\.$/),
  ).toBeVisible();
  await expect(
    page.getByText("İlk rapor olduğu için karşılaştırılacak önceki rapor yok."),
  ).toBeVisible();
});

test("the trades tab lists every notice", async ({ page, request }) => {
  const trades = await fromApi<Trades>(request, `/companies/${COMPANY}/trades`);
  await page.goto(`/${COMPANY}/islemler`);
  await expect(
    page.getByText(
      `Son 12 ayda ${trades.traders.length} kişi ya da kurumdan ${trades.items.length} pay işlemi bildirimi var.`,
    ),
  ).toBeVisible();
  await expect(
    page.locator(`main ul a[href^="/${COMPANY}/aciklama/"]`),
  ).toHaveCount(trades.items.length);
});

test("an unknown filing says so", async ({ page }) => {
  await page.goto(`/${COMPANY}/aciklama/00000000-0000-0000-0000-000000000000`);
  await expect(
    page.getByRole("heading", { name: "Bu açıklama bulunamadı" }),
  ).toBeVisible();
});
