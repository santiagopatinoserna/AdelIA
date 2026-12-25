import { expect, test, type Browser, type BrowserContextOptions, type Page, type Route } from "@playwright/test";
import { Pool } from "pg";

import en from "../messages/en.json";
import es from "../messages/es.json";
import fr from "../messages/fr.json";
import { waitHydrated } from "./utils/ask";
import { seedProfile } from "./utils/seed";
import { seedUserAndSessionCookie } from "./utils/session";

// Día a día (docs/specs/DIA_A_DIA.md; Santiago, 2026-12-21): the part of AdelIA
// about bringing a child up, day by day, written for a mother or a father
// alike. One screen for one child: whose day it is, how old, what is new
// today, one idea, and two folded lists: what most children do by the age
// reached, to tick, and what comes next. What this spec holds, against the
// REAL API (no model is involved, so nothing is mocked but one failure):
//   * the first screen of a phone is the child, the age, today's line and the
//     idea, with nothing to scroll;
//   * a child of four months has the list of four to tick and the list of six
//     as what comes, in Spanish written for parents here;
//   * a tick is saved, survives a reload and shows in Historial as a note;
//   * the sentence about the pediatrician is there while a line is unticked
//     and goes when none is;
//   * a tick that could not be saved is undone and said;
//   * each child has their own ticks;
//   * its door is under "Más" and the menu is still the three it was;
//   * it reads in the three languages, and says whose words they are.

const PHONE: BrowserContextOptions = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };
const NAVIGATION = { timeout: 30_000 };
const ZONE = "Europe/Madrid";

// Born `days` ago in the API's zone. 130 days is four months and some days in
// any month of the year: past the list of four, short of the list of six.
function bornDaysAgo(days: number): string {
  const day = new Date(Date.now() - days * 24 * 60 * 60 * 1000);
  return new Intl.DateTimeFormat("en-CA", { timeZone: ZONE, year: "numeric", month: "2-digit", day: "2-digit" })
    .format(day);
}

const seeded: string[] = [];
test.afterAll(async () => {
  if (!seeded.length) return;
  const pool = new Pool({
    host: process.env.POSTGRES_HOST ?? "localhost",
    port: Number(process.env.POSTGRES_PORT ?? "5434"),
    user: process.env.POSTGRES_USER ?? "adelia",
    password: process.env.POSTGRES_PASSWORD ?? "adelia_dev",
    database: process.env.POSTGRES_DB ?? "adelia",
  });
  try {
    // observations and profiles cascade from users.
    await pool.query("DELETE FROM users WHERE id = ANY($1::uuid[])", [seeded]);
  } finally {
    await pool.end();
  }
});

async function openAs(browser: Browser, tag: string, options: BrowserContextOptions = PHONE) {
  const { cookie, userId } = await seedUserAndSessionCookie(
    `e2e-daily-${tag}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
  );
  seeded.push(userId);
  const profileId = await seedProfile(userId, { displayName: "Nora", dateOfBirth: bornDaysAgo(130) });
  const context = await browser.newContext(options);
  await context.addCookies([cookie]);
  return { context, page: await context.newPage(), userId, profileId };
}

const HANDS = "Se lleva las manos a la boca";
const SAVED = (r: { url(): string }) => r.url().includes("/api/backend/daily/milestones");

// A list is folded behind its row. Opens it if it is closed.
async function openList(page: Page, testId: "daily-reached" | "daily-coming") {
  const list = page.getByTestId(testId);
  await waitHydrated(list.locator("summary"));
  if (!(await list.evaluate((el) => (el as HTMLDetailsElement).open))) await list.locator("summary").click();
  await expect(list.getByRole("checkbox").first()).toBeVisible();
  return list;
}

test("the first screen of a phone: whose day, the age, what is new today and one idea", async ({ browser }) => {
  // Born the same day of the month 5 months ago would turn today; 130 days is
  // never a month's day, so the only line is how far the next list is.
  const { context, page } = await openAs(browser, "first-screen");
  await page.goto("/es/dashboard/dia-a-dia");
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Nora");
  await expect(main.getByTestId("daily-age")).toHaveText(/^4 meses( y \d+ días?)?$/);
  await expect(main.getByTestId("daily-news").getByRole("listitem")).toHaveText(
    [/^(Faltan \d+ días para|Mañana llega) la lista de los 6 meses\.$/]);
  // One idea, of the child's age, written for a parent here.
  const idea = main.getByTestId("daily-idea");
  await expect(idea.getByRole("heading")).toHaveText(es.daily.ideaTitle);
  await expect(idea).toHaveAttribute("data-idea", /^4\.tip\d\d$/);
  const words = await idea.locator("p").innerText();
  expect(words.length).toBeGreaterThan(20);
  expect(words).not.toMatch(/\busted\b|\bsu bebé\b/);
  // All of it above the tab bar, with the second list still folded.
  const bar = (await page.getByRole("navigation", { name: es.dashboard.sectionsLabel }).boundingBox())!;
  const card = (await idea.boundingBox())!;
  expect(card.y + card.height).toBeLessThanOrEqual(bar.y);
  await expect(main.getByTestId("daily-coming").getByRole("checkbox")).toHaveCount(0);
  // Nothing wider than the screen.
  const widths = await page.evaluate(() => ({
    scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
  expect(widths.scroll).toBe(widths.client);
  await page.screenshot({ path: test.info().outputPath("dia-a-dia-390.png") });
  await page.screenshot({ path: test.info().outputPath("dia-a-dia-390-full.png"), fullPage: true });
  await context.close();
});

test("a child of four months: the list of four to tick, open the first time, and the list of six ahead", async ({ browser }) => {
  const { context, page } = await openAs(browser, "page");
  await page.goto("/es/dashboard/dia-a-dia");
  const main = page.getByRole("main");
  const reached = main.getByTestId("daily-reached");
  await waitHydrated(reached.locator("summary"));
  await expect(reached.getByRole("heading", { level: 2 })).toHaveText("Lo que hace la mayoría a los 4 meses");
  // Nothing ticked yet: it is open, and its row says how many there are to look at.
  await expect(reached.getByRole("checkbox")).toHaveCount(13);
  await expect(reached.getByRole("checkbox", { checked: true })).toHaveCount(0);
  await expect(main.getByTestId("daily-reached-left")).toHaveText("13 por mirar");
  // CDC's four areas, each under its name, and sentences that say «tú».
  await expect(reached.getByRole("heading", { level: 3 })).toHaveText(Object.values(es.daily.areas));
  await expect(reached.getByRole("checkbox", { name: "Sonríe él solo para llamar tu atención" })).toBeVisible();
  for (const row of await reached.locator("label").all()) {
    expect((await row.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  }
  const coming = await openList(page, "daily-coming");
  await expect(coming.getByRole("heading", { level: 2 })).toHaveText("Lo que viene: a los 6 meses");
  await expect(coming.getByRole("checkbox")).toHaveCount(12);
  await expect(coming.getByRole("checkbox", { name: "Se ríe", exact: true })).toBeVisible();
  // What it says and what it does not: talk to the pediatrician, it is no test,
  // where the lists come from and who wrote this Spanish.
  await expect(main.getByTestId("daily-note")).toContainText("coméntalo con su pediatra");
  await expect(main.getByTestId("daily-source")).toContainText("No son una prueba");
  const source = main.getByRole("link", { name: /CDC/ });
  await expect(source).toHaveAttribute("href", "https://www.cdc.gov/act-early/es/milestones/4-months.html");
  await expect(source).toContainText("adaptado por AdelIA");
  await expect(main.getByRole("link", { name: es.daily.tellMoreCta })).toHaveAttribute("href", "/es/dashboard");
  await context.close();
});

test("its door is under «Más», and the menu is the three it was", async ({ browser }) => {
  const { context, page } = await openAs(browser, "door");
  await page.goto("/es/dashboard");
  const tabs = page.getByRole("navigation", { name: es.dashboard.sectionsLabel }).getByRole("link");
  await expect(tabs).toHaveText([es.dashboard.navSave, es.dashboard.navHistory, es.dashboard.navAsk]);
  const more = page.getByTestId("panel-more");
  await waitHydrated(more.locator(":scope > summary"));
  await more.locator(":scope > summary").click();
  // The first row of the fold: the one of these that is for every day.
  await expect(more.getByRole("link").first()).toHaveText(es.dashboard.navDaily);
  await more.getByTestId("daily-door").click();
  await expect(page).toHaveURL(/\/es\/dashboard\/dia-a-dia$/, NAVIGATION);
  await expect(page.getByRole("main").getByRole("heading", { level: 1 })).toHaveText("Nora");
  // No tab claims this page, and the three are still the way back.
  await expect(tabs).toHaveText([es.dashboard.navSave, es.dashboard.navHistory, es.dashboard.navAsk]);
  await expect(page.locator('nav [aria-current="page"]:visible')).toHaveCount(0);
  await context.close();
});

test("a tick is saved, is still there after a reload, and is a note in Historial", async ({ browser }) => {
  const { context, page } = await openAs(browser, "tick");
  await page.goto("/es/dashboard/dia-a-dia");
  const box = page.getByRole("checkbox", { name: HANDS });
  await waitHydrated(box);
  const saved = page.waitForResponse(SAVED);
  await box.check();
  expect((await saved).status()).toBe(200);
  await expect(page.getByTestId("daily-reached-left")).toHaveText("12 por mirar");

  // With something ticked the list comes folded, and its row keeps the count.
  await page.reload();
  await expect(page.getByTestId("daily-reached-left")).toHaveText("12 por mirar");
  await expect(page.getByTestId("daily-reached").getByRole("checkbox")).toHaveCount(0);
  const reached = await openList(page, "daily-reached");
  await expect(reached.getByRole("checkbox", { name: HANDS })).toBeChecked();
  await expect(reached.getByRole("checkbox", { checked: true })).toHaveCount(1);

  await page.goto("/es/dashboard/overview");
  await expect(page.getByRole("main").getByText(`Ya lo hace: ${HANDS}`)).toBeVisible(NAVIGATION);

  // Unticking takes the note away again.
  await page.goto("/es/dashboard/dia-a-dia");
  const again = (await openList(page, "daily-reached")).getByRole("checkbox", { name: HANDS });
  const removed = page.waitForResponse(SAVED);
  await again.uncheck();
  expect((await removed).status()).toBe(200);
  await page.goto("/es/dashboard/overview");
  await expect(page.getByRole("main").getByText(`Ya lo hace: ${HANDS}`)).toHaveCount(0);
  await context.close();
});

test("the sentence about the pediatrician is there while a line is unticked", async ({ browser }) => {
  const { context, page } = await openAs(browser, "note");
  await page.goto("/es/dashboard/dia-a-dia");
  const reached = await openList(page, "daily-reached");
  const boxes = reached.getByRole("checkbox");
  await expect(page.getByTestId("daily-note")).toBeVisible();
  for (const box of await boxes.all()) await box.check();
  await expect(reached.getByRole("checkbox", { checked: true })).toHaveCount(13);
  await expect(page.getByTestId("daily-note")).toHaveCount(0);
  await expect(page.getByTestId("daily-reached-left")).toHaveText("Todo marcado");
  // The list did not fold under the thumb at the first tick.
  await boxes.nth(4).uncheck();
  await expect(page.getByTestId("daily-note")).toContainText("coméntalo con su pediatra");
  await expect(page.getByTestId("daily-reached-left")).toHaveText("1 por mirar");
  await context.close();
});

test("a tick that could not be saved is undone, and it is said", async ({ browser }) => {
  const { context, page } = await openAs(browser, "failed");
  await page.goto("/es/dashboard/dia-a-dia");
  const box = page.getByRole("checkbox", { name: HANDS });
  await waitHydrated(box);
  await page.route("**/api/backend/daily/milestones", (route: Route) =>
    route.fulfill({ status: 500, contentType: "application/json", body: "{}" }));
  await box.click();
  await expect(page.getByRole("status").filter({ hasText: es.daily.tickFailed })).toBeVisible();
  await expect(box).not.toBeChecked();
  // And it works again once the API does: the line is not stuck.
  await page.unroute("**/api/backend/daily/milestones");
  const saved = page.waitForResponse(SAVED);
  await box.check();
  expect((await saved).status()).toBe(200);
  await expect(box).toBeChecked();
  await expect(page.getByText(es.daily.tickFailed)).toHaveCount(0);
  await page.reload();
  await expect((await openList(page, "daily-reached")).getByRole("checkbox", { name: HANDS })).toBeChecked();
  await context.close();
});

test("each child has their own list and their own ticks", async ({ browser }) => {
  const { context, page, userId } = await openAs(browser, "siblings");
  // Adel is 13 months old: the list of 12 behind him, the list of 15 ahead.
  await seedProfile(userId, { displayName: "Adel", dateOfBirth: bornDaysAgo(400), isDefault: false });
  await page.goto("/es/dashboard/dia-a-dia");
  const box = page.getByRole("checkbox", { name: HANDS });
  await waitHydrated(box);
  const saved = page.waitForResponse(SAVED);
  await box.check();
  await saved;

  const pills = page.getByRole("navigation", { name: es.daily.childrenLabel });
  await expect(pills.getByRole("link")).toHaveText(["Nora", "Adel"]);
  await pills.getByRole("link", { name: "Adel" }).click();
  await expect(page).toHaveURL(/\/es\/dashboard\/dia-a-dia\?profile=/, NAVIGATION);
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Adel");
  await expect(main.getByTestId("daily-reached").getByRole("heading", { level: 2 }))
    .toHaveText("Lo que hace la mayoría a los 12 meses");
  await expect(main.getByTestId("daily-reached-left")).toHaveText("10 por mirar");
  await expect(main.getByRole("checkbox", { checked: true })).toHaveCount(0);
  await expect(main.getByRole("checkbox", { name: HANDS })).toHaveCount(0);

  await pills.getByRole("link", { name: "Nora" }).click();
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Nora", NAVIGATION);
  await expect((await openList(page, "daily-reached")).getByRole("checkbox", { name: HANDS })).toBeChecked();
  await context.close();
});

test("a child of someone else in the address reads as the account's own default child", async ({ browser }) => {
  const other = await openAs(browser, "other");
  const { context, page, userId } = await openAs(browser, "mine");
  await seedProfile(userId, { displayName: "Adel", dateOfBirth: bornDaysAgo(400), isDefault: false });
  await page.goto(`/es/dashboard/dia-a-dia?profile=${other.profileId}`);
  await expect(page).toHaveURL(/\/es\/dashboard\/dia-a-dia$/, NAVIGATION);
  await expect(page.getByRole("main").getByRole("heading", { level: 1 })).toHaveText("Nora");
  await other.context.close();
  await context.close();
});

for (const [locale, m, first, at, whose] of [
  ["en", en, "Smiles on his own to get your attention", "by 4 months", /Learn the Signs\. Act Early\.”$/],
  ["fr", fr, "Sourit de lui-même pour attirer ton attention", "à 4 mois", /traduit par AdelIA$/],
] as const) {
  test(`${locale}: the page and the lists read in its language`, async ({ browser }) => {
    const { context, page } = await openAs(browser, `lang-${locale}`);
    await page.goto(`/${locale}/dashboard/dia-a-dia`);
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { level: 1 })).toHaveText("Nora");
    await expect(main.getByText(m.daily.title, { exact: true })).toBeVisible();
    await expect(main.getByTestId("daily-reached").getByRole("heading", { level: 2 })).toHaveText(
      m.daily.reachedTitle.replace("{at}", at));
    await expect(main.getByRole("checkbox", { name: first })).toBeVisible();
    // English is CDC's own; French is AdelIA's translation of it and says so.
    const source = main.getByRole("link", { name: /CDC/ });
    await expect(source).toHaveAttribute("href", "https://www.cdc.gov/act-early/milestones/4-months.html");
    await expect(source).toHaveText(whose);
    await context.close();
  });
}
