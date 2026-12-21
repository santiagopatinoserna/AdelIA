import { expect, test, type Browser, type BrowserContextOptions, type Route } from "@playwright/test";
import { Pool } from "pg";

import en from "../messages/en.json";
import es from "../messages/es.json";
import fr from "../messages/fr.json";
import { waitHydrated } from "./utils/ask";
import { seedProfile } from "./utils/seed";
import { seedUserAndSessionCookie } from "./utils/session";

// Día a día (docs/specs/DIA_A_DIA.md; Santiago, 2026-12-21): the part of AdelIA
// about bringing her up, day by day. One screen for one child: how old she is
// today, one idea, what most children do by the age she has reached, to tick,
// and what comes next. What this spec holds, against the REAL API (no model is
// involved, so nothing is mocked but one failure):
//   * a child of four months sees the list of four to tick and the list of six
//     as what comes, in CDC's own words, with one idea of her age;
//   * a tick is saved, survives a reload and shows in Historial as a note;
//   * the sentence about her pediatrician is there while a line is unticked
//     and goes when none is;
//   * a tick that could not be saved is undone and said;
//   * each child has her own ticks;
//   * it reads in the three languages, and French says whose translation it is.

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

test("a child of four months: her age, one idea, the list of four to tick and the list of six ahead", async ({ browser }) => {
  const { context, page } = await openAs(browser, "page");
  await page.goto("/es/dashboard/dia-a-dia");
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Día a día con Nora");
  await expect(main.getByTestId("daily-age")).toHaveText(/^4 meses( y \d+ días?)?$/);
  // One idea, of her age, with words in it.
  const idea = main.getByTestId("daily-idea");
  await expect(idea.getByRole("heading")).toHaveText(es.daily.ideaTitle);
  await expect(idea).toHaveAttribute("data-idea", /^4\.tip\d\d$/);
  expect((await idea.locator("p").innerText()).length).toBeGreaterThan(20);

  const reached = main.getByTestId("daily-reached");
  const coming = main.getByTestId("daily-coming");
  await expect(reached.getByRole("heading", { level: 2 })).toHaveText("Lo que hace la mayoría a los 4 meses");
  await expect(coming.getByRole("heading", { level: 2 })).toHaveText("Lo que viene: a los 6 meses");
  await expect(reached.getByRole("checkbox")).toHaveCount(13);
  await expect(coming.getByRole("checkbox")).toHaveCount(12);
  await expect(reached.getByRole("checkbox", { checked: true })).toHaveCount(0);
  // CDC's four areas, each under its name, and its sentences word for word.
  await expect(reached.getByRole("heading", { level: 3 })).toHaveText(Object.values(es.daily.areas));
  await expect(reached.getByRole("checkbox", { name: "Sonríe solito para llamar su atención" })).toBeVisible();
  await expect(coming.getByRole("checkbox", { name: "Se ríe", exact: true })).toBeVisible();
  // What it says and what it does not: talk to her pediatrician, it is no test,
  // and where the lists come from.
  await expect(main.getByTestId("daily-note")).toContainText("coméntalo con su pediatra");
  await expect(main.getByTestId("daily-source")).toContainText("No son una prueba");
  await expect(main.getByRole("link", { name: /CDC/ })).toHaveAttribute(
    "href", "https://www.cdc.gov/act-early/es/milestones/4-months.html");
  // The tab is the current one, and the way to tell more is the field of Guardar.
  await expect(page.locator('nav [aria-current="page"]:visible')).toHaveText(es.dashboard.navDaily);
  await expect(main.getByRole("link", { name: es.daily.tellMoreCta })).toHaveAttribute("href", "/es/dashboard");

  // A phone: nothing wider than the screen, and each line a target for a thumb.
  const widths = await page.evaluate(() => ({
    scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
  expect(widths.scroll).toBe(widths.client);
  for (const row of await reached.locator("label").all()) {
    expect((await row.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  }
  await page.screenshot({ path: test.info().outputPath("dia-a-dia-390.png"), fullPage: true });
  await context.close();
});

test("a tick is saved, is still there after a reload, and is a note in Historial", async ({ browser }) => {
  const { context, page } = await openAs(browser, "tick");
  await page.goto("/es/dashboard/dia-a-dia");
  const box = page.getByRole("checkbox", { name: HANDS });
  await waitHydrated(box);
  const saved = page.waitForResponse((r) => r.url().includes("/api/backend/daily/milestones"));
  await box.check();
  expect((await saved).status()).toBe(200);

  await page.reload();
  await expect(page.getByRole("checkbox", { name: HANDS })).toBeChecked();
  await expect(page.getByTestId("daily-reached").getByRole("checkbox", { checked: true })).toHaveCount(1);

  await page.goto("/es/dashboard/overview");
  await expect(page.getByRole("main").getByText(`Ya lo hace: ${HANDS}`)).toBeVisible(NAVIGATION);

  // Unticking takes the note away again.
  await page.goto("/es/dashboard/dia-a-dia");
  const again = page.getByRole("checkbox", { name: HANDS });
  await waitHydrated(again);
  const removed = page.waitForResponse((r) => r.url().includes("/api/backend/daily/milestones"));
  await again.uncheck();
  expect((await removed).status()).toBe(200);
  await page.goto("/es/dashboard/overview");
  await expect(page.getByRole("main").getByText(`Ya lo hace: ${HANDS}`)).toHaveCount(0);
  await context.close();
});

test("the sentence about her pediatrician is there while a line is unticked", async ({ browser }) => {
  const { context, page } = await openAs(browser, "note");
  await page.goto("/es/dashboard/dia-a-dia");
  const boxes = page.getByTestId("daily-reached").getByRole("checkbox");
  await waitHydrated(boxes.first());
  await expect(page.getByTestId("daily-note")).toBeVisible();
  for (const box of await boxes.all()) await box.check();
  await expect(page.getByTestId("daily-reached").getByRole("checkbox", { checked: true })).toHaveCount(13);
  await expect(page.getByTestId("daily-note")).toHaveCount(0);
  await boxes.nth(4).uncheck();
  await expect(page.getByTestId("daily-note")).toContainText("coméntalo con su pediatra");
  await context.close();
});

test("a tick that could not be saved is undone, and she is told", async ({ browser }) => {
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
  await box.check();
  await expect(box).toBeChecked();
  await expect(page.getByText(es.daily.tickFailed)).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("checkbox", { name: HANDS })).toBeChecked();
  await context.close();
});

test("each child has her own list and her own ticks", async ({ browser }) => {
  const { context, page, userId } = await openAs(browser, "siblings");
  // Adel is 13 months old: the list of 12 behind him, the list of 15 ahead.
  await seedProfile(userId, { displayName: "Adel", dateOfBirth: bornDaysAgo(400), isDefault: false });
  await page.goto("/es/dashboard/dia-a-dia");
  const box = page.getByRole("checkbox", { name: HANDS });
  await waitHydrated(box);
  const saved = page.waitForResponse((r) => r.url().includes("/api/backend/daily/milestones"));
  await box.check();
  await saved;

  const pills = page.getByRole("navigation", { name: es.daily.childrenLabel });
  await expect(pills.getByRole("link")).toHaveText(["Nora", "Adel"]);
  await pills.getByRole("link", { name: "Adel" }).click();
  await expect(page).toHaveURL(/\/es\/dashboard\/dia-a-dia\?profile=/, NAVIGATION);
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Día a día con Adel");
  await expect(main.getByTestId("daily-reached").getByRole("heading", { level: 2 }))
    .toHaveText("Lo que hace la mayoría a los 12 meses");
  await expect(main.getByRole("checkbox", { checked: true })).toHaveCount(0);
  await expect(main.getByRole("checkbox", { name: HANDS })).toHaveCount(0);

  await pills.getByRole("link", { name: "Nora" }).click();
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Día a día con Nora", NAVIGATION);
  await expect(main.getByRole("checkbox", { name: HANDS })).toBeChecked();
  await context.close();
});

test("a child of someone else in the address reads as her own default child", async ({ browser }) => {
  const other = await openAs(browser, "other");
  const { context, page } = await openAs(browser, "mine");
  await page.goto(`/es/dashboard/dia-a-dia?profile=${other.profileId}`);
  await expect(page).toHaveURL(/\/es\/dashboard\/dia-a-dia$/, NAVIGATION);
  await expect(page.getByRole("main").getByRole("heading", { level: 1 })).toHaveText("Día a día con Nora");
  await other.context.close();
  await context.close();
});

for (const [locale, m, first, at] of [
  ["en", en, "Smiles on his own to get your attention", "by 4 months"],
  ["fr", fr, "Sourit de lui-même pour attirer ton attention", "à 4 mois"],
] as const) {
  test(`${locale}: the page and the lists read in its language`, async ({ browser }) => {
    const { context, page } = await openAs(browser, `lang-${locale}`);
    await page.goto(`/${locale}/dashboard/dia-a-dia`);
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { level: 1 })).toHaveText(
      m.daily.titleWithName.replace("{name}", "Nora"));
    await expect(main.getByTestId("daily-reached").getByRole("heading", { level: 2 })).toHaveText(
      m.daily.reachedTitle.replace("{at}", at));
    await expect(main.getByRole("checkbox", { name: first })).toBeVisible();
    // English is CDC's; French is AdelIA's translation of it and says so.
    const source = main.getByRole("link", { name: /CDC/ });
    await expect(source).toHaveAttribute("href", "https://www.cdc.gov/act-early/milestones/4-months.html");
    if (locale === "fr") await expect(source).toContainText("traduit par AdelIA");
    await context.close();
  });
}
