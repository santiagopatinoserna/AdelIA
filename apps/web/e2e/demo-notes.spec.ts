import { expect, test, type Page } from "@playwright/test";
import { Pool } from "pg";

import en from "../messages/en.json";
import es from "../messages/es.json";
import fr from "../messages/fr.json";
import { waitHydrated } from "./utils/ask";
import { forceKeylessDemo } from "./utils/keyless-demo";

// Lucía arrives with a week of notes (docs/specs/ADELIA_SIMPLE.md, item 5 of
// the order of work, 2026-12-15). The landing's first suggestion asks them
// back, and the answer is her own numbers with the trend, counted by code:
//   * the landing offers the question first, in the three languages, the same
//     sentence the ask screen offers;
//   * one tap opens her guest space and the panel answers from Lucía's week,
//     with the trend card, and Historial lists the same feeds by day;
//   * when no guest space can be opened the landing draws the same answer
//     itself (the keyless /api/demo/ask), with the same card.
// Against the REAL API with no model key: the rules route the question and
// agent/diary adds it up, so nothing is mocked and no model can be reached.

const CATALOGS = { es, en, fr } as const;
const YESTERDAY = "ayer: 6 tomas, 760 ml";

function pgPool() {
  return new Pool({
    host: process.env.POSTGRES_HOST ?? "localhost",
    port: Number(process.env.POSTGRES_PORT ?? "5434"),
    user: process.env.POSTGRES_USER ?? "adelia",
    password: process.env.POSTGRES_PASSWORD ?? "adelia_dev",
    database: process.env.POSTGRES_DB ?? "adelia",
  });
}

// A guest is a row like any account: the ones this spec opens are removed.
const guests: string[] = [];
test.afterAll(async () => {
  if (!guests.length) return;
  const pool = pgPool();
  try {
    await pool.query("DELETE FROM documents WHERE user_id = ANY($1::uuid[])", [guests]);
    await pool.query("DELETE FROM users WHERE id = ANY($1::uuid[])", [guests]);
  } finally {
    await pool.end();
  }
});

function firstSuggestion(page: Page) {
  return page.locator('[data-testid="demo-ask"] ul button').first();
}

for (const locale of ["es", "en", "fr"] as const) {
  test(`landing ${locale}: the first suggestion asks her notes back`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`/${locale}`);
    await expect(firstSuggestion(page).locator("strong")).toHaveText(
      CATALOGS[locale].showcaseAsk.fed,
    );
    await expect(page.locator('[data-testid="demo-ask"] ul button')).toHaveCount(3);
  });
}

test("one tap on the landing: the panel answers from Lucía's week, and Historial lists it", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/es");
  await waitHydrated(page.locator("#demo-question"));
  await firstSuggestion(page).click();

  // Her guest space, with the question asked once and answered from her notes.
  await expect(page).toHaveURL(/\/es\/dashboard\/?$/, { timeout: 30_000 });
  const id = await page.evaluate(async () => {
    const s = await fetch("/api/auth/session").then((r) => r.json());
    return s?.user?.id as string | undefined;
  });
  if (id) guests.push(id);
  const answer = page.locator('[data-role="assistant"]').first();
  await expect(answer).toContainText("Tomas, últimos 7 días", { timeout: 30_000 });
  await expect(answer.getByRole("listitem")).toHaveCount(6);
  await expect(answer.getByRole("listitem").first()).toHaveText(YESTERDAY);
  await expect(answer).toContainText("Lo último: ayer a las 20:30, 130 ml.");
  // The trend, drawn: a bar a day, yesterday's the last, read out as one label.
  const card = page.getByTestId("trend-card");
  await expect(card).toHaveCount(1);
  await expect(card).toHaveAttribute("data-style", "bars");
  await expect(card.getByRole("img")).toHaveAccessibleName(/6 tomas, 760 ml$/);
  // Counted, not composed: no source is cited under her own numbers.
  await expect(page.getByTestId("evidence-card")).toHaveCount(0);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    "the answer scrolls sideways at 390 px",
  ).toBe(true);

  // Historial: the same feeds, by day, with the hour she noted each one.
  await page.goto("/es/dashboard/overview");
  const feeds = page.getByRole("main").locator('li[data-kind="feed"]');
  await expect(feeds.filter({ hasText: /^20:30Toma: 130 ml$/ })).not.toHaveCount(0);
  expect(await feeds.count()).toBeGreaterThanOrEqual(6);

  // And the ask screen's second example: her weight, the report's and her own.
  await page.goto("/es/dashboard/preguntar");
  const weight = page.getByTestId("ask-example-weight");
  await waitHydrated(weight);
  await weight.click();
  const curve = page.locator('[data-role="assistant"]').last();
  await expect(curve).toContainText("6,4 kg (informe)", { timeout: 30_000 });
  await expect(curve).toContainText("6,8 kg");
  await expect(curve).toContainText("+0,4 kg en 21 días");
  await expect(page.getByTestId("trend-card").last()).toHaveAttribute("data-style", "line");
});

test("no guest space: the landing draws the same answer itself, with the trend", async ({
  page,
}) => {
  await forceKeylessDemo(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/es");
  await waitHydrated(page.locator("#demo-question"));
  await firstSuggestion(page).click();

  const answer = page.getByTestId("demo-answer");
  await expect(answer).toBeVisible({ timeout: 30_000 });
  await expect(page).toHaveURL(/\/es\/?$/);
  // Titled as what it is: not a plan, not an answer from the sources.
  await expect(page.locator("#demo-answer-title")).toHaveText(es.demo.notesAnswerTitle);
  await expect(answer).toContainText("Tomas, últimos 7 días");
  await expect(answer.getByRole("listitem")).toHaveCount(6);
  await expect(answer.getByRole("listitem").first()).toHaveText(YESTERDAY);
  const card = answer.getByTestId("trend-card");
  await expect(card).toHaveCount(1);
  await expect(card).toHaveAttribute("data-style", "bars");
  await expect(card.getByRole("img")).toHaveAccessibleName(/6 tomas, 760 ml$/);
  // The fixed clinical line stays; nothing is cited under her own numbers.
  await expect(page.getByTestId("answer-disclaimer")).toBeVisible();
  await expect(answer.getByTestId("evidence-card")).toHaveCount(0);
  await expect(page.getByTestId("ask-another")).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    "the landing's answer scrolls sideways at 390 px",
  ).toBe(true);
});
