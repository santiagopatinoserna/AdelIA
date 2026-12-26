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
// alike. One page under the child's name, read from top to bottom: a game for
// today, what has to be done today, and ONE list of the child's age where a
// line the child does is filled and ticked and the rest are empty rings. What
// this spec holds, against the REAL API (no model; only failures are mocked):
//   * the first screen of a phone is the child, the age and a game, with
//     nothing to scroll and nothing to open; «Otro juego» shows another;
//   * a reminder is typed and added, ticked, there after a reload, removed;
//     water for a baby of four months comes with CDC's line; a warning sign
//     is not kept and sends the parent to Preguntar;
//   * the list of the age is on the page, one row per area that says how many
//     of its lines are ticked and opens to tick them; the two counts at the top
//     open every area, narrowed, and a chip folds it back; every line a 44 px
//     target; a tick fills its row at once, moves the counts, survives a
//     reload and is a note in Historial;
//   * the sentence about the pediatrician is there while a line is unticked;
//   * a tick that could not be saved is undone and said;
//   * each child has their own; its door is the fourth tab of the menu; it
//     reads in the three languages.
// Since 2026-12-26 («hay que leer demasiado», docs/specs/MENOS_LEER_2026-12.md)
// nothing on the page explains how to use it: no line under the list's title,
// no countdown to the next list, no «lo que marcas queda anotado», and the two
// counts are written once, at the top (three buttons over the list repeated
// them).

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

// The two counts at the top: the lines ticked, and those of the age left.
async function counts(page: Page) {
  return Promise.all(["knows", "learn"].map((id) => page.getByTestId(`daily-count-${id}`).innerText()));
}

// Every link and button of the page is a 44 px target: «Cuéntamelo», CDC's
// link and «Anotar» were 18, 18 and 24 px tall (usability run, 2026-12-26).
async function atLeast44(locator: ReturnType<Page["locator"]>, what: string) {
  const box = (await locator.boundingBox())!;
  expect(box.height, `${what} height`).toBeGreaterThanOrEqual(44);
  expect(box.width, `${what} width`).toBeGreaterThanOrEqual(44);
}

// «knows» and «learn» press that count; «all» takes any narrowing away and
// opens every area of the list, so each of its lines is on the page.
async function show(page: Page, which: "all" | "knows" | "learn") {
  if (which === "all") {
    const chip = page.getByTestId("daily-filter-clear");
    if (await chip.count()) await chip.click();
    const areas = page.getByTestId("daily-reached").getByTestId("daily-area");
    await waitHydrated(areas.first().locator("summary"));
    for (const area of await areas.all()) {
      if (!(await area.evaluate((el) => (el as HTMLDetailsElement).open))) await area.locator("summary").click();
      await expect(area).toHaveJSProperty("open", true);
    }
    return;
  }
  const button = page.getByTestId(`daily-show-${which}`);
  await waitHydrated(button);
  if ((await button.getAttribute("aria-pressed")) !== "true") await button.click();
  await expect(button).toHaveAttribute("aria-pressed", "true");
}

// Writes a reminder in the one field and adds it. Returns the response.
async function remind(page: Page, what: string, options: { time?: string; everyDay?: boolean } = {}) {
  const todo = page.getByTestId("daily-todo");
  const field = todo.getByLabel(es.daily.todoWhat);
  await waitHydrated(field);
  await field.fill(what);
  if (options.time) await todo.getByLabel(es.daily.todoTime).fill(options.time);
  if (options.everyDay) await todo.getByLabel(es.daily.everyDayLabel).check();
  const saved = page.waitForResponse((r) => REMINDER(r) && r.request().method() === "POST");
  await todo.getByRole("button", { name: es.daily.todoSave }).click();
  return saved;
}

test("the first screen of a phone: whose day, the age and a game to play", async ({ browser }) => {
  const { context, page } = await openAs(browser, "first-screen");
  await page.goto("/es/dashboard/dia-a-dia");
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Nora");
  await expect(main.getByTestId("daily-age")).toHaveText(/^4 meses( y \d+ días?)?$/);
  // 130 days is never a month's day, so nothing is new today: the countdown to
  // the next list («Faltan 62 días para…») is not a line of the page any more.
  await expect(main.getByTestId("daily-news")).toHaveCount(0);
  await expect(main).not.toContainText("la lista de los 6 meses");
  // What the child knows and what is left, counted, before any scrolling.
  await expect(main.getByTestId("daily-glance").getByRole("button")).toHaveText(["0Ya sabe", "13Por aprender"]);
  // Side by side, and with nothing ticked neither carries a tick.
  const [knows, learn] = await Promise.all(
    (await main.getByTestId("daily-glance").getByRole("button").all()).map((link) => link.boundingBox()));
  expect(knows!.y).toBe(learn!.y);
  // Each label whole and on one line: «Por aprender» was once cut to «Por apren…».
  for (const link of await main.getByTestId("daily-glance").getByRole("button").all()) {
    expect(await link.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
    expect((await link.boundingBox())!.height).toBeLessThanOrEqual(52);
  }
  await expect(main.getByTestId("daily-glance").locator("svg")).toHaveCount(0);
  // Nothing sits over the child's name: the page is the child's.
  expect(await main.evaluate((el) => el.firstElementChild?.tagName)).toBe("H1");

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
  // Nothing is behind a tab: the game, today, the list and the advice are one page.
  await expect(main.getByRole("tab")).toHaveCount(0);
  await expect(main.getByRole("heading", { level: 2 })).toHaveText([
    es.daily.playTitle, es.daily.todoTitle, "Lo que hace la mayoría a los 4 meses",
    "Lo que viene: a los 6 meses", es.daily.tipTitle]);
  const tip = main.getByTestId("daily-tip");
  await expect(tip).toHaveAttribute("data-idea", /^4\.tip(05|06|08|09|14)$/);
  // What it is and is not, and whose words.
  await expect(main.getByTestId("daily-source")).toContainText("No son una prueba");
  const source = main.getByRole("link", { name: /CDC/ });
  await expect(source).toHaveAttribute("href", "https://www.cdc.gov/act-early/es/milestones/4-months.html");
  await expect(source).toContainText("adaptado por AdelIA");
  // Three words a thumb could not hit: each a whole target now.
  await atLeast44(source, "CDC's link");
  await atLeast44(main.getByRole("link", { name: es.daily.tellMoreCta }), es.daily.tellMoreCta);
  await atLeast44(main.getByTestId("daily-vaccines").getByRole("link", { name: es.daily.vaccinesCta }),
    es.daily.vaccinesCta);
  // How to use it is not written on it.
  for (const gone of ["Toca lo que ya hace", "queda anotado en su historial", "no está en la lista"]) {
    await expect(main, gone).not.toContainText(gone);
  }
  await page.screenshot({ path: test.info().outputPath("dia-a-dia-390-full.png"), fullPage: true });
  await context.close();
});

test("the page in the dark, and on a desktop, with ticks and reminders on it", async ({ browser }) => {
  const dark = await openAs(browser, "dark", { ...PHONE, colorScheme: "dark" });
  await dark.page.goto("/es/dashboard/dia-a-dia");
  expect((await (await remind(dark.page, "Vitamina D", { time: "09:00", everyDay: true })).status())).toBe(201);
  await show(dark.page, "all");
  for (const name of [HANDS, "Sonríe él solo para llamar tu atención"]) {
    const saved = dark.page.waitForResponse(SAVED);
    await dark.page.getByRole("checkbox", { name }).check();
    await saved;
  }
  await dark.page.getByTestId("daily-todo").getByRole("checkbox", { name: /^Vitamina D/ }).check();
  await dark.page.waitForTimeout(400);  // the fill of a tick is a 150 ms transition
  for (const [name, y] of [["top", 0], ["list", 760], ["move", 1250], ["end", 1700]] as const) {
    await dark.page.evaluate((top) => window.scrollTo(0, top), y);
    await dark.page.screenshot({ path: test.info().outputPath(`dia-a-dia-dark-${name}.png`) });
  }
  await dark.page.emulateMedia({ colorScheme: "light" });
  await dark.page.waitForTimeout(400);
  for (const [name, y] of [["top", 0], ["list", 760], ["move", 1250], ["end", 1700]] as const) {
    await dark.page.evaluate((top) => window.scrollTo(0, top), y);
    await dark.page.screenshot({ path: test.info().outputPath(`dia-a-dia-light-${name}.png`) });
  }
  await dark.context.close();

  const wide = await openAs(browser, "wide", { viewport: { width: 1280, height: 900 } });
  await wide.page.goto("/es/dashboard/dia-a-dia");
  await expect(wide.page.getByTestId("daily-play")).toBeVisible();
  // A column to read, not a page stretched to the window.
  expect((await wide.page.getByTestId("daily-play").boundingBox())!.width).toBeLessThanOrEqual(680);
  await wide.page.screenshot({ path: test.info().outputPath("dia-a-dia-1280.png") });
  await wide.context.close();
});

test("a reminder is typed and added, ticked, there after a reload, and removed", async ({ browser }) => {
  const { context, page } = await openAs(browser, "todo");
  await page.goto("/es/dashboard/dia-a-dia");
  const todo = page.getByTestId("daily-todo");
  // Before any reminder the list already has one line: the doses of a child
  // of four months that nobody has noted, in the words of Guardar's card.
  await expect(todo.getByRole("checkbox")).toHaveCount(0);
  const doses = todo.getByTestId("daily-vaccines");
  await expect(doses).toContainText(/^\d+ vacunas? pendientes?/);
  await expect(doses.getByRole("link", { name: es.daily.vaccinesCta })).toHaveAttribute("href", "/es/dashboard");
  // The hour and «todos los días» wait until something is typed.
  await expect(todo.getByTestId("daily-todo-options")).toHaveCount(0);
  const field = todo.getByLabel(es.daily.todoWhat);
  await waitHydrated(field);
  // «+» with nothing typed puts the cursor in the field and saves nothing.
  await todo.getByRole("button", { name: es.daily.todoSave }).click();
  await expect(field).toBeFocused();
  await expect(todo.getByRole("checkbox")).toHaveCount(0);
  await field.fill("Vitamina D");
  // No Telegram chat linked: the page does not promise a message.
  await expect(page.getByTestId("daily-todo-how")).toContainText(es.daily.todoHowPage);
  await expect(todo.getByRole("link", { name: es.daily.todoLinkTelegram }))
    .toHaveAttribute("href", "/es/dashboard/ingestion/telegram");
  expect((await (await remind(page, "Vitamina D", { time: "09:00", everyDay: true })).status())).toBe(201);
  const vitamin = todo.getByRole("checkbox", { name: /^Vitamina D/ });
  await expect(vitamin).not.toBeChecked();
  await expect(todo.getByRole("listitem").filter({ hasText: "Vitamina D" })).toContainText("09:00 · todos los días");
  await expect(field).toHaveValue("");

  // One without an hour goes after it, with Enter.
  await field.fill("Comprar pañales");
  let saved = page.waitForResponse(REMINDER);
  await field.press("Enter");
  expect((await saved).status()).toBe(201);
  await expect(todo.getByRole("checkbox")).toHaveCount(2);

  saved = page.waitForResponse(REMINDER);
  await vitamin.check();
  expect((await saved).status()).toBe(200);
  await page.reload();
  const again = page.getByTestId("daily-todo");
  await expect(again.getByRole("checkbox", { name: /^Vitamina D/ })).toBeChecked();
  await expect(again.getByRole("checkbox", { name: /^Comprar pañales/ })).not.toBeChecked();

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
  expect((await (await remind(page, "Darle agua")).status())).toBe(201);
  await expect(todo.getByRole("listitem").filter({ hasText: "Darle agua" }))
    .toContainText("Antes de los 6 meses, más o menos, a un bebé no se le da agua");

  expect((await (await remind(page, "no respira bien y está azul")).status())).toBe(422);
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
  const field = todo.getByLabel(es.daily.todoWhat);
  await waitHydrated(field);
  await field.fill("Baño");
  await page.route("**/api/backend/daily/reminders", (route: Route) =>
    route.fulfill({ status: 500, contentType: "application/json", body: "{}" }));
  await todo.getByRole("button", { name: es.daily.todoSave }).click();
  await expect(page.getByRole("status").filter({ hasText: es.daily.todoFailed })).toBeVisible();
  // The words are still in the field, to try again.
  await expect(field).toHaveValue("Baño");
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

test("the list of the age is on the page, by area, and the list of six is folded under it", async ({ browser }) => {
  const { context, page } = await openAs(browser, "page");
  await page.goto("/es/dashboard/dia-a-dia");
  const reached = page.getByTestId("daily-reached");
  await expect(reached.getByRole("heading", { level: 2 })).toHaveText("Lo que hace la mayoría a los 4 meses");
  // Under the title, one line and the areas: no sentence on how to tick and
  // no buttons. The line stays: an unticked line is never a verdict
  // (docs/specs/DIA_A_DIA.md, «Ningún veredicto»).
  await expect(reached.getByText(es.daily.learnHint)).toBeVisible();
  await expect(reached.locator("h2 + p + ul")).toHaveCount(1);
  await expect(reached.locator("button")).toHaveCount(0);
  // CDC's four areas, one row each, with how many of its lines are ticked:
  // the list is read in four numbers and opened where she wants to tick.
  const areas = reached.getByTestId("daily-area");
  await expect(areas).toHaveCount(4);
  await expect(reached.getByRole("checkbox")).toHaveCount(0);
  const totals = await Promise.all((await areas.all()).map(async (area) => {
    const count = (await area.getByTestId("daily-area-count").innerText()).match(/^0 de (\d+)$/);
    expect(count, await area.innerText()).not.toBeNull();
    return Number(count![1]);
  }));
  expect(totals.reduce((a, b) => a + b, 0)).toBe(13);
  for (const area of await areas.all()) await atLeast44(area.locator("summary"), "an area");
  await areas.first().locator("summary").click();
  await expect(reached.getByRole("checkbox")).toHaveCount(totals[0]);
  await show(page, "all");
  await expect(reached.getByRole("checkbox")).toHaveCount(13);
  expect(await counts(page)).toEqual(["0", "13"]);
  // «Por aprender» at the top opens every area, narrowed, and says so over
  // the list with a chip that folds it back.
  await show(page, "learn");
  await expect(reached.getByRole("checkbox")).toHaveCount(13);
  const chip = reached.getByTestId("daily-filter-clear");
  await expect(chip).toHaveText(es.daily.tabLearn);
  await atLeast44(chip, "the chip");
  await chip.click();
  await expect(page.getByTestId("daily-show-learn")).toHaveAttribute("aria-pressed", "false");
  await expect(reached.getByRole("checkbox")).toHaveCount(0);
  await show(page, "all");
  // CDC's four areas, each under its name, and sentences that say «tú».
  await expect(reached.getByRole("heading", { level: 3 })).toHaveText(Object.values(es.daily.areas));
  await expect(reached.getByRole("checkbox", { name: "Sonríe él solo para llamar tu atención" })).toBeVisible();
  // Every line is a target for a thumb, and the box is the whole row.
  for (const row of await reached.locator("label").all()) {
    const label = (await row.boundingBox())!;
    const box = (await row.getByRole("checkbox").boundingBox())!;
    expect(label.height).toBeGreaterThanOrEqual(44);
    expect(box.width).toBeGreaterThanOrEqual(label.width - 2);
  }
  await expect(reached.getByTestId("daily-note")).toContainText("coméntalo con su pediatra");
  const coming = page.getByTestId("daily-coming");
  await expect(coming.getByRole("checkbox")).toHaveCount(0);
  await coming.locator("summary").click();
  await expect(coming.getByRole("heading", { level: 2 })).toHaveText("Lo que viene: a los 6 meses");
  await expect(coming.getByRole("checkbox")).toHaveCount(12);
  await expect(coming.getByRole("checkbox", { name: "Se ríe", exact: true })).toBeVisible();
  await expect(page.getByRole("main").getByRole("link", { name: es.daily.tellMoreCta }))
    .toHaveAttribute("href", "/es/dashboard");
  await context.close();
});

// It was a row under «Más» on the home (2026-12-21): the screen meant for every
// day was the one a parent had to look for (2026-12-26). Now it is a tab, and
// «Más» does not repeat it (UX_PRINCIPLES 18: one door each).
test("its door is the fourth tab, and «Más» does not repeat it", async ({ browser }) => {
  const { context, page } = await openAs(browser, "door");
  await page.goto("/es/dashboard");
  const MENU = [es.dashboard.navSave, es.dashboard.navHistory, es.dashboard.navAsk, es.dashboard.navDaily];
  const tabs = page.getByRole("navigation", { name: es.dashboard.sectionsLabel }).getByRole("link");
  await expect(tabs).toHaveText(MENU);
  const more = page.getByTestId("panel-more");
  await waitHydrated(more.locator(":scope > summary"));
  await more.locator(":scope > summary").click();
  await expect(more.getByRole("link", { name: es.dashboard.navDaily })).toHaveCount(0);
  await expect(more.getByTestId("daily-door")).toHaveCount(0);
  await tabs.nth(3).click();
  await expect(page).toHaveURL(/\/es\/dashboard\/dia-a-dia$/, NAVIGATION);
  await expect(page.getByRole("main").getByRole("heading", { level: 1 })).toHaveText("Nora");
  // Its tab says where she is.
  await expect(tabs).toHaveText(MENU);
  await expect(tabs.nth(3)).toHaveAttribute("aria-current", "page");
  await expect(page.locator('nav [aria-current="page"]:visible')).toHaveCount(1);
  await context.close();
});

test("a tick fills its row, moves the counts, survives a reload and is a note in Historial", async ({ browser }) => {
  const { context, page } = await openAs(browser, "tick");
  await page.goto("/es/dashboard/dia-a-dia");
  const reached = page.getByTestId("daily-reached");
  // Nothing ticked: «Ya sabe» says so.
  await show(page, "knows");
  await expect(reached.getByTestId("daily-empty")).toHaveText(es.daily.knowsEmpty);
  await show(page, "all");
  const box = reached.getByRole("checkbox", { name: HANDS });
  const row = reached.locator("label").filter({ hasText: HANDS });
  const empty = await row.evaluate((el) => getComputedStyle(el).backgroundColor);
  const saved = page.waitForResponse(SAVED);
  await box.check();
  expect((await saved).status()).toBe(200);
  // The line stays under the thumb, filled, and the counts move.
  await expect(box).toBeChecked();
  await expect(reached.getByRole("checkbox")).toHaveCount(13);
  await expect.poll(() => row.evaluate((el) => getComputedStyle(el).backgroundColor)).not.toBe(empty);
  expect(await counts(page)).toEqual(["1", "12"]);
  const glance = page.getByTestId("daily-glance").getByRole("button");
  await expect(glance).toHaveText(["1Ya sabe", "12Por aprender"]);
  await expect(glance.first().locator("svg")).toHaveCount(1);
  // The line at the top leads to the list, narrowed to what it counts.
  await glance.first().click();
  await expect(page.getByTestId("daily-show-knows")).toHaveAttribute("aria-pressed", "true");
  await expect(reached.getByRole("checkbox")).toHaveCount(1);
  await expect(reached).toBeInViewport();

  // Narrowed, each line is where it belongs.
  await show(page, "knows");
  await expect(reached.getByRole("checkbox")).toHaveCount(1);
  await expect(reached.getByRole("checkbox", { name: HANDS })).toBeChecked();
  await expect(reached.getByRole("heading", { level: 3 })).toHaveText([es.daily.areas.movement]);
  await show(page, "learn");
  await expect(reached.getByRole("checkbox")).toHaveCount(12);
  await expect(reached.getByRole("checkbox", { name: HANDS })).toHaveCount(0);

  await page.reload();
  expect(await counts(page)).toEqual(["1", "12"]);
  // Folded again, the area says it: one of its lines is ticked.
  await expect(page.getByTestId("daily-area").filter({ hasText: es.daily.areas.movement })
    .getByTestId("daily-area-count")).toHaveText(/^1 de \d+$/);
  await show(page, "all");
  await expect(page.getByTestId("daily-reached").getByRole("checkbox", { name: HANDS })).toBeChecked();
  await page.screenshot({ path: test.info().outputPath("dia-a-dia-ticked.png"), fullPage: true });

  await page.goto("/es/dashboard/overview");
  await expect(page.getByRole("main").getByText(`Ya lo hace: ${HANDS}`)).toBeVisible(NAVIGATION);

  // Unticking it takes the note away again.
  await page.goto("/es/dashboard/dia-a-dia");
  await show(page, "all");
  const again = page.getByTestId("daily-reached").getByRole("checkbox", { name: HANDS });
  await waitHydrated(again);
  const removed = page.waitForResponse(SAVED);
  await again.uncheck();
  expect((await removed).status()).toBe(200);
  expect(await counts(page)).toEqual(["0", "13"]);
  await page.goto("/es/dashboard/overview");
  await expect(page.getByRole("main").getByText(`Ya lo hace: ${HANDS}`)).toHaveCount(0);
  await context.close();
});

test("the sentence about the pediatrician is there while a line is unticked", async ({ browser }) => {
  const { context, page } = await openAs(browser, "note");
  await page.goto("/es/dashboard/dia-a-dia");
  const reached = page.getByTestId("daily-reached");
  await expect(reached.getByTestId("daily-note")).toBeVisible();
  await show(page, "all");
  await waitHydrated(reached.getByRole("checkbox").first());
  for (const box of await reached.getByRole("checkbox").all()) await box.check();
  await expect.poll(() => counts(page)).toEqual(["13", "0"]);
  await expect(reached.getByTestId("daily-note")).toHaveCount(0);
  await show(page, "learn");
  await expect(reached.getByTestId("daily-empty")).toHaveText(es.daily.allTicked);
  await show(page, "all");
  await reached.getByRole("checkbox").nth(4).uncheck();
  await expect.poll(() => counts(page)).toEqual(["12", "1"]);
  await expect(reached.getByTestId("daily-note")).toContainText("coméntalo con su pediatra");
  await context.close();
});

test("a tick that could not be saved is undone, and it is said", async ({ browser }) => {
  const { context, page } = await openAs(browser, "failed");
  await page.goto("/es/dashboard/dia-a-dia");
  await show(page, "all");
  const box = page.getByTestId("daily-reached").getByRole("checkbox", { name: HANDS });
  await waitHydrated(box);
  await page.route("**/api/backend/daily/milestones", (route: Route) =>
    route.fulfill({ status: 500, contentType: "application/json", body: "{}" }));
  await box.click();
  await expect(page.getByRole("status").filter({ hasText: es.daily.tickFailed })).toBeVisible();
  await expect(box).not.toBeChecked();
  expect(await counts(page)).toEqual(["0", "13"]);
  // And it works again once the API does: the line is not stuck.
  await page.unroute("**/api/backend/daily/milestones");
  const saved = page.waitForResponse(SAVED);
  await box.check();
  expect((await saved).status()).toBe(200);
  await expect(page.getByText(es.daily.tickFailed)).toHaveCount(0);
  await page.reload();
  expect(await counts(page)).toEqual(["1", "12"]);
  await context.close();
});

test("each child has their own lists, ticks and reminders", async ({ browser }) => {
  const { context, page, userId } = await openAs(browser, "siblings");
  // Adel is 13 months old: the list of 12 behind him, the list of 15 ahead.
  await seedProfile(userId, { displayName: "Adel", dateOfBirth: bornDaysAgo(400), isDefault: false });
  await page.goto("/es/dashboard/dia-a-dia");
  await show(page, "all");
  const box = page.getByTestId("daily-reached").getByRole("checkbox", { name: HANDS });
  await waitHydrated(box);
  const saved = page.waitForResponse(SAVED);
  await box.check();
  await saved;
  expect((await (await remind(page, "Baño")).status())).toBe(201);

  const pills = page.getByRole("navigation", { name: es.daily.childrenLabel });
  await expect(pills.getByRole("link")).toHaveText(["Nora", "Adel"]);
  await pills.getByRole("link", { name: "Adel" }).click();
  await expect(page).toHaveURL(/\/es\/dashboard\/dia-a-dia\?profile=/, NAVIGATION);
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Adel");
  expect(await counts(page)).toEqual(["0", "10"]);
  await expect(main.getByTestId("daily-play")).toHaveAttribute("data-idea", /^12\.tip\d\d$/);
  await expect(main.getByTestId("daily-reached").getByRole("heading", { level: 2 }))
    .toHaveText("Lo que hace la mayoría a los 12 meses");
  await show(page, "all");
  await expect(main.getByTestId("daily-reached").getByRole("checkbox")).toHaveCount(10);
  await expect(main.getByRole("checkbox", { name: HANDS })).toHaveCount(0);
  await expect(main.getByTestId("daily-todo").getByRole("checkbox")).toHaveCount(0);

  await pills.getByRole("link", { name: "Nora" }).click();
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Nora", NAVIGATION);
  expect(await counts(page)).toEqual(["1", "12"]);
  await expect(main.getByTestId("daily-todo").getByRole("checkbox", { name: /^Baño/ })).toBeVisible();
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
    await expect(main.getByTestId("daily-play").getByRole("heading")).toHaveText(m.daily.playTitle);
    await expect(main.getByTestId("daily-todo").getByRole("heading")).toHaveText(m.daily.todoTitle);
    const reached = main.getByTestId("daily-reached");
    await expect(reached.getByRole("heading", { level: 2 })).toHaveText(m.daily.reachedTitle.replace("{at}", at));
    const counts = main.getByTestId("daily-glance").getByRole("button");
    await expect(counts).toHaveText([`0${m.daily.tabKnows}`, `13${m.daily.tabLearn}`]);
    // The two counts fit a phone in every language, each on one line.
    for (const control of await counts.all()) {
      expect(await control.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
      expect((await control.boundingBox())!.height).toBeLessThanOrEqual(52);
    }
    await show(page, "all");
    await expect(reached.getByRole("checkbox", { name: first })).toBeVisible();
    // English is CDC's own; French is AdelIA's translation of it and says so.
    const source = main.getByRole("link", { name: /CDC/ });
    await expect(source).toHaveAttribute("href", "https://www.cdc.gov/act-early/milestones/4-months.html");
    await expect(source).toHaveText(whose);
    await page.screenshot({ path: test.info().outputPath(`dia-a-dia-${locale}.png`) });
    await context.close();
  });
}

// The three links of the page that are neither a row nor a button. The
// production usability run of 2026-12-26 measured them under a thumb:
// «Cuéntamelo» 76x18 («Tell me» 45x18), CDC's page 211x18 in English and two
// lines of 41 in Spanish and French, «Anotar» 24 tall. Each is now a 44 px
// target through padding the line does not see: the sentence and the row keep
// the height they had, and the extra band answers a tap. The hooks the
// production suites look for are on them, and on the reminder field.
const LINKS = ["daily-tell-more", "daily-vaccines-link", "daily-source-link"] as const;

for (const [locale, m] of [["es", es], ["en", en], ["fr", fr]] as const) {
  test(`${locale}: the links of the page are 44 px targets and the lines keep their height`, async ({ browser }) => {
    const { context, page } = await openAs(browser, `targets-${locale}`);
    await page.goto(`/${locale}/dashboard/dia-a-dia`);
    const main = page.getByRole("main");
    const todo = main.getByTestId("daily-todo");
    await expect(todo.getByTestId("daily-todo-field")).toHaveAttribute("aria-label", m.daily.todoWhat);
    await expect(todo.getByTestId("daily-todo-add")).toHaveAttribute("aria-label", m.daily.todoSave);
    await expect(main.getByTestId("daily-tell-more")).toHaveText(m.daily.tellMoreCta);
    await expect(main.getByTestId("daily-vaccines-link")).toHaveText(m.daily.vaccinesCta);
    await expect(main.getByTestId("daily-source-link")).toHaveText(/^CDC/);

    for (const width of [360, 390, 430]) {
      await page.setViewportSize({ width, height: 844 });
      for (const id of LINKS) {
        const where = `${id} at ${width}`;
        const link = main.getByTestId(id);
        const box = (await link.boundingBox())!;
        expect(box.width, `${where}: width`).toBeGreaterThanOrEqual(44 - 0.05);
        expect(box.height, `${where}: height`).toBeGreaterThanOrEqual(44 - 0.05);
        const seen = await link.evaluate((el) => {
          el.scrollIntoView({ block: "center", behavior: "instant" });
          // Every line of a link that wraps is its own band to press, and a
          // tap near its top or bottom edge lands on the link, not on the
          // words around it.
          const rects = [...el.getClientRects()].filter((r) => r.width > 1);
          const lands = rects.every((r) =>
            [r.top + 2, r.bottom - 2].every((y) => {
              const hit = document.elementFromPoint(r.left + Math.min(r.width / 2, 20), y);
              return !!hit && (el === hit || el.contains(hit));
            }));
          // The paragraph, or the row, with the link as plain words: the same
          // height, so the bigger target moved nothing on the page.
          const holder = el.parentElement!;
          const tall = holder.getBoundingClientRect().height;
          const style = el.getAttribute("style");
          el.setAttribute("style", "padding: 0 !important; margin: 0 !important; display: inline !important");
          const plain = holder.getBoundingClientRect().height;
          if (style === null) el.removeAttribute("style");
          else el.setAttribute("style", style);
          return {
            lands,
            lines: rects.map((r) => r.height),
            tall,
            plain,
            sideways: document.documentElement.scrollWidth > innerWidth,
          };
        });
        for (const h of seen.lines) expect(h, `${where}: one line of it`).toBeGreaterThanOrEqual(44 - 0.05);
        expect(seen.lands, `${where}: a tap on its edge`).toBe(true);
        expect(Math.abs(seen.tall - seen.plain), `${where}: the line keeps its height`).toBeLessThanOrEqual(0.5);
        expect(seen.sideways, `${where}: nothing sideways`).toBe(false);
      }
    }

    // What the eye sees at 360, light and dark, to check by hand.
    await page.setViewportSize({ width: 360, height: 844 });
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      for (const id of LINKS) {
        await main.getByTestId(id).evaluate((el) => el.scrollIntoView({ block: "center", behavior: "instant" }));
        await page.screenshot({ path: test.info().outputPath(`targets-${locale}-360-${scheme}-${id}.png`) });
      }
    }
    await context.close();
  });
}
