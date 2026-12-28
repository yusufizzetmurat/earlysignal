import { checkPage, expect, test } from "./fixtures";

test.use({ viewport: { width: 360, height: 740 } });

test("the menu opens, takes the focus and closes with Escape", async ({
  page,
}) => {
  await page.goto("/DM01");
  await page.waitForLoadState("networkidle");
  const button = page.getByRole("button", { name: "Menü" });
  await button.click();
  const menu = page.getByRole("navigation", { name: "Ana menü" });
  await expect(menu.getByRole("link", { name: "Piyasa" })).toBeFocused();
  await checkPage(page);
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(button).toBeFocused();
});

test("the menu reaches every section and is closed on return", async ({
  page,
}) => {
  await page.goto("/DM01");
  await page.waitForLoadState("networkidle");
  const button = page.getByRole("button", { name: "Menü" });
  for (const [name, path] of [
    ["Tarayıcı", "/tarayici"],
    ["Rapor sezonu", "/rapor-sezonu"],
    ["Yöntem", "/yontem"],
    ["Piyasa", "/"],
  ]) {
    await button.click();
    await page
      .getByRole("navigation", { name: "Ana menü" })
      .getByRole("link", { name, exact: true })
      .click();
    await expect(page).toHaveURL(path);
    await expect(button).toHaveAttribute("aria-expanded", "false");
  }
  await page.goBack();
  await expect(page).toHaveURL("/yontem");
  await expect(button).toHaveAttribute("aria-expanded", "false");
});
