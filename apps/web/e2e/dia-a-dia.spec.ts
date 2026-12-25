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
// alike. Under the child's name and age, three tabs for the three things a
// parent wants to know: what to play and what has to be done today, what the
// child already does, and what is left to learn. What this spec holds,
// against the REAL API (no model is involved; only failures are mocked):
//   * the first screen of a phone is the child, the age, today's line, the
//     tabs and a game, with nothing to scroll; «Otro juego» shows another;
//   * a reminder is written, ticked, still there after a reload and removed;
//     water for a baby of four months comes with CDC's line; a warning sign
//     is not kept and sends the parent to Preguntar;
//   * a line ticked under «Por aprender» is under «Ya sabe» at once, after a
//     reload, and in Historial as a note; the counts on the tabs follow;
//   * the sentence about the pediatrician is there while a line is unticked;
//   * a tick that could not be saved is undone and said;
//   * each child has their own; its door is under "Más" and the menu is still
//     the three it was; it reads in the three languages.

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
const REMINDER = (r: { url(): string }) => r.url().includes("/api/backend/daily/reminders");

async function openTab(page: Page, name: string) {
  const tab = page.getByRole("tab", { name: new RegExp(`^${name}`) });
  await waitHydrated(tab);
  await tab.click();
  await expect(tab).toHaveAttribute("aria-selected", "true");
  return page.getByRole("tabpanel", { name: new RegExp(`^${name}`) });
}

test("the first screen of a phone: whose day, the age, the three tabs and a game to play", async ({ browser }) => {
  const { context, page } = await openAs(browser, "first-screen");
  await page.goto("/es/dashboard/dia-a-dia");
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Nora");
  await expect(main.getByTestId("daily-age")).toHaveText(/^4 meses( y \d+ días?)?$/);
  // 130 days is never a month's day: the only line is how far the next list is.
  await expect(main.getByTestId("daily-news").getByRole("listitem")).toHaveText(
    [/^(Faltan \d+ días para|Mañana llega) la lista de los 6 meses\.$/]);
  await expect(main.getByRole("tab")).toHaveText(["Hoy", "Ya sabe0", "Por aprender13"]);
  await expect(main.getByRole("tab", { name: /^Hoy/ })).toHaveAttribute("aria-selected", "true");

  // A game of the child's age, written for a parent here, and another on request.
  const play = main.getByTestId("daily-play");
  await expect(play.getByRole("heading")).toHaveText(es.daily.playTitle);
  await expect(play).toHaveAttribute("data-idea", /^4\.tip\d\d$/);
  const first = await play.locator("p").innerText();
  expect(first.length).toBeGreaterThan(20);
  expect(first).not.toMatch(/\busted\b|\bsu bebé\b/);
  await expect(play.getByText("1 de 14")).toBeVisible();
  // All of it above the tab bar of the app, nothing wider than the screen.
  const bar = (await page.getByRole("navigation", { name: es.dashboard.sectionsLabel }).boundingBox())!;
  const card = (await play.boundingBox())!;
  expect(card.y + card.height).toBeLessThanOrEqual(bar.y);
  const widths = await page.evaluate(() => ({
    scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
  expect(widths.scroll).toBe(widths.client);
  await page.screenshot({ path: test.info().outputPath("dia-a-dia-390.png") });

  const another = play.getByRole("button", { name: es.daily.playAnother });
  await waitHydrated(another);
  const firstId = await play.getAttribute("data-idea");
  await another.click();
  await expect(play.getByText("2 de 14")).toBeVisible();
  expect(await play.getAttribute("data-idea")).not.toBe(firstId);
  expect(await play.locator("p").innerText()).not.toBe(first);
  // And one piece of advice, which is not a game.
  const tip = main.getByTestId("daily-tip");
  await expect(tip.getByRole("heading")).toHaveText(es.daily.tipTitle);
  await expect(tip).toHaveAttribute("data-idea", /^4\.tip(05|06|08|09|14)$/);
  // What it is and is not, and whose words: under every tab.
  await expect(main.getByTestId("daily-source")).toContainText("No son una prueba");
  const source = main.getByRole("link", { name: /CDC/ });
  await expect(source).toHaveAttribute("href", "https://www.cdc.gov/act-early/es/milestones/4-months.html");
  await expect(source).toContainText("adaptado por AdelIA");
  await page.screenshot({ path: test.info().outputPath("dia-a-dia-390-full.png"), fullPage: true });
  await context.close();
});

test("a reminder is written, ticked, there after a reload, and removed", async ({ browser }) => {
  const { context, page } = await openAs(browser, "todo");
  await page.goto("/es/dashboard/dia-a-dia");
  const todo = page.getByTestId("daily-todo");
  // Before any reminder the list already has one line: the doses of a child
  // of four months that nobody has noted, in the words of Guardar's card.
  await expect(todo.getByRole("checkbox")).toHaveCount(0);
  await expect(todo.getByTestId("daily-vaccines")).toContainText(/2 meses/);
  // No Telegram chat linked: the page does not promise a message.
  await expect(page.getByTestId("daily-todo-how")).toContainText(es.daily.todoHowPage);
  await expect(todo.getByRole("link", { name: es.daily.todoLinkTelegram }))
    .toHaveAttribute("href", "/es/dashboard/ingestion/telegram");

  const add = todo.getByRole("button", { name: es.daily.todoAdd });
  await waitHydrated(add);
  await add.click();
  await todo.getByLabel(es.daily.todoWhat).fill("Vitamina D");
  await todo.getByLabel(es.daily.todoTime).fill("09:00");
  await todo.getByLabel(es.daily.everyDayLabel).check();
  let saved = page.waitForResponse(REMINDER);
  await todo.getByRole("button", { name: es.daily.todoSave }).click();
  expect((await saved).status()).toBe(201);
  const vitamin = todo.getByRole("checkbox", { name: /^Vitamina D/ });
  await expect(vitamin).not.toBeChecked();
  await expect(todo.getByRole("listitem").filter({ hasText: "Vitamina D" })).toContainText("09:00 · todos los días");

  // One without an hour goes after it.
  await todo.getByRole("button", { name: es.daily.todoAdd }).click();
  await todo.getByLabel(es.daily.todoWhat).fill("Comprar pañales");
  saved = page.waitForResponse(REMINDER);
  await todo.getByLabel(es.daily.todoWhat).press("Enter");
  expect((await saved).status()).toBe(201);
  await expect(todo.getByRole("checkbox")).toHaveCount(2);

  saved = page.waitForResponse(REMINDER);
  await vitamin.check();
  expect((await saved).status()).toBe(200);
  await page.reload();
  const again = page.getByTestId("daily-todo");
  await expect(again.getByRole("checkbox", { name: /^Vitamina D/ })).toBeChecked();
  await expect(again.getByRole("checkbox", { name: /^Comprar pañales/ })).not.toBeChecked();
  await page.screenshot({ path: test.info().outputPath("dia-a-dia-todo.png"), fullPage: true });

  const remove = again.getByRole("button", { name: "Quitar «Comprar pañales»" });
  await waitHydrated(remove);
  saved = page.waitForResponse(REMINDER);
  await remove.click();
  expect((await saved).status()).toBe(204);
  await page.reload();
  await expect(page.getByTestId("daily-todo").getByRole("checkbox")).toHaveCount(1);
  await context.close();
});

test("water for a baby of four months comes with its line, and a warning sign is not kept", async ({ browser }) => {
  const { context, page } = await openAs(browser, "water");
  await page.goto("/es/dashboard/dia-a-dia");
  const todo = page.getByTestId("daily-todo");
  const add = todo.getByRole("button", { name: es.daily.todoAdd });
  await waitHydrated(add);
  await add.click();
  await todo.getByLabel(es.daily.todoWhat).fill("Darle agua");
  let saved = page.waitForResponse(REMINDER);
  await todo.getByRole("button", { name: es.daily.todoSave }).click();
  expect((await saved).status()).toBe(201);
  await expect(todo.getByRole("listitem").filter({ hasText: "Darle agua" }))
    .toContainText("Antes de los 6 meses, más o menos, a un bebé no se le da agua");

  await todo.getByRole("button", { name: es.daily.todoAdd }).click();
  await todo.getByLabel(es.daily.todoWhat).fill("no respira bien y está azul");
  saved = page.waitForResponse(REMINDER);
  await todo.getByRole("button", { name: es.daily.todoSave }).click();
  expect((await saved).status()).toBe(422);
  const flag = page.getByTestId("daily-todo-flag");
  await expect(flag).toContainText(es.daily.todoFlag);
  await expect(flag.getByRole("link", { name: es.daily.todoFlagCta })).toHaveAttribute("href", "/es/dashboard/preguntar");
  await expect(todo.getByRole("checkbox", { name: /respira/ })).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("daily-todo").getByRole("checkbox")).toHaveCount(1);
  await context.close();
});

test("a reminder that could not be saved is said, and one that could not be ticked is undone", async ({ browser }) => {
  const { context, page } = await openAs(browser, "todo-failed");
  await page.goto("/es/dashboard/dia-a-dia");
  const todo = page.getByTestId("daily-todo");
  const add = todo.getByRole("button", { name: es.daily.todoAdd });
  await waitHydrated(add);
  await add.click();
  await todo.getByLabel(es.daily.todoWhat).fill("Baño");
  await page.route("**/api/backend/daily/reminders", (route: Route) =>
    route.fulfill({ status: 500, contentType: "application/json", body: "{}" }));
  await todo.getByRole("button", { name: es.daily.todoSave }).click();
  await expect(page.getByRole("status").filter({ hasText: es.daily.todoFailed })).toBeVisible();
  // The words are still in the field, to try again.
  await expect(todo.getByLabel(es.daily.todoWhat)).toHaveValue("Baño");
  await page.unroute("**/api/backend/daily/reminders");
  const saved = page.waitForResponse(REMINDER);
  await todo.getByRole("button", { name: es.daily.todoSave }).click();
  expect((await saved).status()).toBe(201);
  const bath = todo.getByRole("checkbox", { name: /^Baño/ });
  await page.route("**/api/backend/daily/reminders/*/done", (route: Route) =>
    route.fulfill({ status: 500, contentType: "application/json", body: "{}" }));
  await bath.click();
  await expect(page.getByRole("status").filter({ hasText: es.daily.tickFailed })).toBeVisible();
  await expect(bath).not.toBeChecked();
  await context.close();
});

test("«Por aprender»: the list of four to tick, by area, and the list of six ahead", async ({ browser }) => {
  const { context, page } = await openAs(browser, "page");
  await page.goto("/es/dashboard/dia-a-dia");
  const learn = await openTab(page, "Por aprender");
  const reached = learn.getByTestId("daily-reached");
  await expect(reached.getByRole("heading", { level: 2 })).toHaveText("Lo que hace la mayoría a los 4 meses");
  await expect(reached.getByText(es.daily.learnHint)).toBeVisible();
  await expect(reached.getByRole("checkbox")).toHaveCount(13);
  // CDC's four areas, each under its name, and sentences that say «tú».
  await expect(reached.getByRole("heading", { level: 3 })).toHaveText(Object.values(es.daily.areas));
  await expect(reached.getByRole("checkbox", { name: "Sonríe él solo para llamar tu atención" })).toBeVisible();
  for (const row of await reached.locator("label").all()) {
    expect((await row.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  }
  await expect(learn.getByTestId("daily-note")).toContainText("coméntalo con su pediatra");
  const coming = learn.getByTestId("daily-coming");
  await expect(coming.getByRole("checkbox")).toHaveCount(0);
  await coming.locator("summary").click();
  await expect(coming.getByRole("heading", { level: 2 })).toHaveText("Lo que viene: a los 6 meses");
  await expect(coming.getByRole("checkbox")).toHaveCount(12);
  await expect(coming.getByRole("checkbox", { name: "Se ríe", exact: true })).toBeVisible();
  await expect(learn.getByRole("link", { name: es.daily.tellMoreCta })).toHaveAttribute("href", "/es/dashboard");
  await page.screenshot({ path: test.info().outputPath("dia-a-dia-learn.png"), fullPage: true });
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
  // No tab of the menu claims this page, and the three are still the way back.
  await expect(tabs).toHaveText([es.dashboard.navSave, es.dashboard.navHistory, es.dashboard.navAsk]);
  await expect(page.locator('nav [aria-current="page"]:visible')).toHaveCount(0);
  await context.close();
});

test("a line ticked is under «Ya sabe» at once, after a reload, and a note in Historial", async ({ browser }) => {
  const { context, page } = await openAs(browser, "tick");
  await page.goto("/es/dashboard/dia-a-dia");
  // Nothing ticked: «Ya sabe» says so and leads to the list.
  const empty = await openTab(page, "Ya sabe");
  await expect(empty.getByTestId("daily-knows-empty")).toContainText(es.daily.knowsEmpty);
  await empty.getByRole("button", { name: es.daily.knowsEmptyCta }).click();
  const learn = page.getByRole("tabpanel", { name: /^Por aprender/ });
  const saved = page.waitForResponse(SAVED);
  await learn.getByRole("checkbox", { name: HANDS }).check();
  expect((await saved).status()).toBe(200);
  // The line stays under the thumb, ticked, and the two counts move.
  await expect(learn.getByRole("checkbox", { name: HANDS })).toBeChecked();
  await expect(learn.getByRole("checkbox")).toHaveCount(13);
  await expect(page.getByTestId("daily-count-knows")).toHaveText("1");
  await expect(page.getByTestId("daily-count-learn")).toHaveText("12");

  // On the next visit to each tab it is where it belongs.
  const listed = await openTab(page, "Ya sabe");
  await expect(listed.getByRole("checkbox", { name: HANDS })).toBeChecked();
  await expect((await openTab(page, "Por aprender")).getByRole("checkbox")).toHaveCount(12);

  await page.reload();
  await expect(page.getByTestId("daily-count-knows")).toHaveText("1");
  const knows = await openTab(page, "Ya sabe");
  await expect(knows.getByRole("checkbox")).toHaveCount(1);
  await expect(knows.getByRole("checkbox", { name: HANDS })).toBeChecked();
  await expect(knows.getByRole("heading", { level: 3 })).toHaveText([es.daily.areas.movement]);
  await page.screenshot({ path: test.info().outputPath("dia-a-dia-knows.png"), fullPage: true });

  await page.goto("/es/dashboard/overview");
  await expect(page.getByRole("main").getByText(`Ya lo hace: ${HANDS}`)).toBeVisible(NAVIGATION);

  // Unticking it under «Ya sabe» takes the note away again.
  await page.goto("/es/dashboard/dia-a-dia");
  const back = await openTab(page, "Ya sabe");
  const removed = page.waitForResponse(SAVED);
  await back.getByRole("checkbox", { name: HANDS }).uncheck();
  expect((await removed).status()).toBe(200);
  await expect(page.getByTestId("daily-count-learn")).toHaveText("13");
  await page.goto("/es/dashboard/overview");
  await expect(page.getByRole("main").getByText(`Ya lo hace: ${HANDS}`)).toHaveCount(0);
  await context.close();
});

test("the sentence about the pediatrician is there while a line is unticked", async ({ browser }) => {
  const { context, page } = await openAs(browser, "note");
  await page.goto("/es/dashboard/dia-a-dia");
  const learn = await openTab(page, "Por aprender");
  const reached = learn.getByTestId("daily-reached");
  await expect(learn.getByTestId("daily-note")).toBeVisible();
  await expect(reached.getByRole("checkbox")).toHaveCount(13);
  for (const box of await reached.getByRole("checkbox").all()) await box.check();
  await expect(page.getByTestId("daily-count-knows")).toHaveText("13");
  await expect(page.getByTestId("daily-count-learn")).toHaveText("0");
  await expect(learn.getByTestId("daily-note")).toHaveCount(0);
  // Unticked under «Ya sabe», it is left to learn again, with the sentence.
  const knows = await openTab(page, "Ya sabe");
  await expect(knows.getByRole("checkbox")).toHaveCount(13);
  await openTab(page, "Por aprender");
  await expect(learn.getByTestId("daily-all-ticked")).toHaveText(es.daily.allTicked);
  await openTab(page, "Ya sabe");
  await knows.getByRole("checkbox").nth(4).uncheck();
  await expect(page.getByTestId("daily-count-learn")).toHaveText("1");
  await openTab(page, "Por aprender");
  await expect(reached.getByRole("checkbox")).toHaveCount(1);
  await expect(learn.getByTestId("daily-note")).toContainText("coméntalo con su pediatra");
  await context.close();
});

test("a tick that could not be saved is undone, and it is said", async ({ browser }) => {
  const { context, page } = await openAs(browser, "failed");
  await page.goto("/es/dashboard/dia-a-dia");
  const learn = await openTab(page, "Por aprender");
  const box = learn.getByRole("checkbox", { name: HANDS });
  await page.route("**/api/backend/daily/milestones", (route: Route) =>
    route.fulfill({ status: 500, contentType: "application/json", body: "{}" }));
  await box.click();
  await expect(page.getByRole("status").filter({ hasText: es.daily.tickFailed })).toBeVisible();
  await expect(box).not.toBeChecked();
  await expect(page.getByTestId("daily-count-knows")).toHaveText("0");
  // And it works again once the API does: the line is not stuck.
  await page.unroute("**/api/backend/daily/milestones");
  const saved = page.waitForResponse(SAVED);
  await box.check();
  expect((await saved).status()).toBe(200);
  await expect(page.getByText(es.daily.tickFailed)).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("daily-count-knows")).toHaveText("1");
  await context.close();
});

test("each child has their own lists, ticks and reminders", async ({ browser }) => {
  const { context, page, userId } = await openAs(browser, "siblings");
  // Adel is 13 months old: the list of 12 behind him, the list of 15 ahead.
  await seedProfile(userId, { displayName: "Adel", dateOfBirth: bornDaysAgo(400), isDefault: false });
  await page.goto("/es/dashboard/dia-a-dia");
  const learn = await openTab(page, "Por aprender");
  const saved = page.waitForResponse(SAVED);
  await learn.getByRole("checkbox", { name: HANDS }).check();
  await saved;

  const pills = page.getByRole("navigation", { name: es.daily.childrenLabel });
  await expect(pills.getByRole("link")).toHaveText(["Nora", "Adel"]);
  await pills.getByRole("link", { name: "Adel" }).click();
  await expect(page).toHaveURL(/\/es\/dashboard\/dia-a-dia\?profile=/, NAVIGATION);
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Adel");
  await expect(main.getByRole("tab")).toHaveText(["Hoy", "Ya sabe0", "Por aprender10"]);
  await expect(main.getByTestId("daily-play")).toHaveAttribute("data-idea", /^12\.tip\d\d$/);
  const his = await openTab(page, "Por aprender");
  await expect(his.getByTestId("daily-reached").getByRole("heading", { level: 2 }))
    .toHaveText("Lo que hace la mayoría a los 12 meses");
  await expect(his.getByRole("checkbox", { name: HANDS })).toHaveCount(0);

  await pills.getByRole("link", { name: "Nora" }).click();
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Nora", NAVIGATION);
  await expect(main.getByTestId("daily-count-knows")).toHaveText("1");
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
    await expect(main.getByRole("tab")).toHaveText(
      [m.daily.tabToday, `${m.daily.tabKnows}0`, `${m.daily.tabLearn}13`]);
    await expect(main.getByTestId("daily-play").getByRole("heading")).toHaveText(m.daily.playTitle);
    await expect(main.getByTestId("daily-todo").getByRole("heading")).toHaveText(m.daily.todoTitle);
    // The three tabs fit a phone in every language.
    for (const tab of await main.getByRole("tab").all()) {
      expect(await tab.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
    }
    const learn = await openTab(page, m.daily.tabLearn);
    await expect(learn.getByTestId("daily-reached").getByRole("heading", { level: 2 })).toHaveText(
      m.daily.reachedTitle.replace("{at}", at));
    await expect(learn.getByRole("checkbox", { name: first })).toBeVisible();
    // English is CDC's own; French is AdelIA's translation of it and says so.
    const source = main.getByRole("link", { name: /CDC/ });
    await expect(source).toHaveAttribute("href", "https://www.cdc.gov/act-early/milestones/4-months.html");
    await expect(source).toHaveText(whose);
    await context.close();
  });
}
