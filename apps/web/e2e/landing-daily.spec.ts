import { expect, test } from "@playwright/test";

import enMessages from "@/messages/en.json";
import esMessages from "@/messages/es.json";
import frMessages from "@/messages/fr.json";
import { forceKeylessDemo } from "./utils/keyless-demo";

// Día a día on the landing (December redesign, docs/specs/REDISENO_2026-12.md):
// the landing did not show it, and it is the part of AdelIA for bringing a
// child up (docs/specs/DIA_A_DIA.md). This file pins that:
//
//   * on a phone it comes after the first screen, which stays the question,
//     and after the cookie banner, which stays right under that screen;
//   * on a desktop it sits beside the question, in the first screen;
//   * it says what the page is in its own words (its name and one line), and
//     the picture of the page is hidden from a screen reader;
//   * its button opens the real Día a día with Lucía, in a guest space, and
//     says so when no space can be opened.

const MESSAGES = { es: esMessages, en: enMessages, fr: frMessages } as const;
const LOCALES = ["es", "en", "fr"] as const;
const PHONE = { width: 390, height: 844 };

for (const locale of LOCALES) {
  test(`${locale}: on a phone, Día a día comes after the first screen and the banner`, async ({
    browser,
  }) => {
    const m = MESSAGES[locale];
    const context = await browser.newContext({ viewport: PHONE, isMobile: true, hasTouch: true });
    const page = await context.newPage();
    await page.goto(`/${locale}`);

    const daily = page.getByTestId("landing-daily");
    await expect(daily.getByRole("heading", { level: 2 })).toHaveText(m.dashboard.navDaily);
    await expect(daily).toContainText(m.home.dailyLine);
    const box = (await daily.boundingBox())!;
    expect(box.y, "Día a día inside the first screen").toBeGreaterThanOrEqual(PHONE.height);
    const banner = (await page.getByTestId("consent-banner").boundingBox())!;
    expect(box.y, "Día a día above the cookie banner").toBeGreaterThanOrEqual(
      banner.y + banner.height,
    );

    // The picture is a picture: the game is in it, hidden from a screen reader.
    await expect(daily.locator('[aria-hidden="true"]').first()).toContainText(m.daily.playTitle);
    const open = daily.getByTestId("landing-daily-open");
    await expect(open).toHaveText(m.home.dailyTry.replace("{name}", "Lucía"));
    expect((await open.boundingBox())!.height, "touch height").toBeGreaterThanOrEqual(44);
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    expect(sideways, "scrolls sideways").toBe(false);
    await context.close();
  });
}

test("on a desktop, Día a día sits beside the question, in the first screen", async ({
  browser,
}) => {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  await page.goto("/es");
  const question = (await page.locator("#demo-question").boundingBox())!;
  const daily = (await page.getByTestId("landing-daily").boundingBox())!;
  expect(daily.x, "to the right of the question").toBeGreaterThan(question.x + question.width);
  expect(daily.y + daily.height, "whole in the first screen").toBeLessThanOrEqual(900);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await context.close();
});

test("its button opens the real Día a día with Lucía", async ({ page }) => {
  await page.goto("/es");
  await page.getByTestId("landing-daily-open").click();
  await expect(page).toHaveURL(/\/es\/dashboard\/dia-a-dia$/, { timeout: 30_000 });
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Lucía");
});

test("when no space can be opened, it says so and the landing stays", async ({ page }) => {
  await forceKeylessDemo(page);
  await page.goto("/es");
  await page.getByTestId("landing-daily-open").click();
  await expect(page.getByTestId("landing-daily").getByRole("alert")).toHaveText(
    esMessages.demo.errorUnavailable,
  );
  await expect(page).toHaveURL(/\/es$/);
});
