import { expect, test, type Browser, type BrowserContextOptions } from "@playwright/test";
import { Pool } from "pg";

import en from "../messages/en.json";
import es from "../messages/es.json";
import fr from "../messages/fr.json";
import { CHECKIN_PROMPTS } from "../lib/checkin";
import { ask, waitHydrated } from "./utils/ask";
import { seedProfile } from "./utils/seed";
import { seedUserAndSessionCookie } from "./utils/session";

// "Quitar antes de añadir" (docs/specs/ADELIA_SIMPLE.md, item 4 of the order
// of work, 2026-12-15). The menu was the three things AdelIA does: Guardar,
// Historial, Preguntar. The phone's tab bar had five tabs and the desktop
// header six sections, and the same destinations were repeated in a row of
// pills on Historial, a link in the corner of the home, a button in the top
// bar and the command palette. Since 2026-12-26 («hay que leer demasiado»,
// docs/specs/MENOS_LEER_2026-12.md) the first one is «Anotar», which says what
// is done there, and Día a día, the screen meant for every day, is the fourth
// tab instead of a row under «Más». What this spec holds:
//   * four entries, in this order, in the three languages, on the phone and
//     on a wide screen, each one arriving and marked as the current one;
//   * "Preguntar" answers from what she noted, with the trend, in one tap, and
//     the conversation is still there when she goes back to "Guardar";
//   * what left the menu is hidden, not deleted: every page still answers,
//     and the ones that hold something of hers have a door under "Más";
//   * settings is one tap from every screen (the gear), since export and
//     erasure live there.
// Against the REAL API with no model key: the question about her notes is
// answered in code (agent/diary), so nothing is mocked.

const CATALOGS = { es, en, fr } as const;
const PHONE: BrowserContextOptions = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };
const WIDE: BrowserContextOptions = { viewport: { width: 1280, height: 900 } };

function pgPool() {
  return new Pool({
    host: process.env.POSTGRES_HOST ?? "localhost",
    port: Number(process.env.POSTGRES_PORT ?? "5434"),
    user: process.env.POSTGRES_USER ?? "adelia",
    password: process.env.POSTGRES_PASSWORD ?? "adelia_dev",
    database: process.env.POSTGRES_DB ?? "adelia",
  });
}

const seeded: string[] = [];
test.afterAll(async () => {
  if (!seeded.length) return;
  const pool = pgPool();
  try {
    // observations, profiles and threads cascade from users.
    await pool.query("DELETE FROM users WHERE id = ANY($1::uuid[])", [seeded]);
  } finally {
    await pool.end();
  }
});

async function openAs(browser: Browser, tag: string, options: BrowserContextOptions) {
  const { cookie, userId } = await seedUserAndSessionCookie(
    `e2e-menu-${tag}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
  );
  seeded.push(userId);
  const profileId = await seedProfile(userId, { displayName: "Nora", dateOfBirth: "2026-07-10" });
  const context = await browser.newContext(options);
  await context.addCookies([cookie]);
  return { context, page: await context.newPage(), userId, profileId };
}

// A feed she noted `daysAgo` days back, at `hour` in the API's zone
// (Europe/Madrid, agent/graph.LOCAL_TZ), whatever the hour the suite runs.
async function feed(userId: string, profileId: string, ml: number, daysAgo: number, hour: number) {
  const pool = pgPool();
  try {
    await pool.query(
      `INSERT INTO observations (user_id, profile_id, kind, value, unit, text, observed_at, source)
       VALUES ($1, $2, 'feed', $3, 'ml', $4,
               (((now() AT TIME ZONE 'Europe/Madrid')::date - $5::int + $6::time)
                 AT TIME ZONE 'Europe/Madrid'), 'agent')`,
      [userId, profileId, ml, `e2e feed ${ml}`, daysAgo, `${hour}:00`],
    );
  } finally {
    await pool.end();
  }
}

for (const locale of ["es", "en", "fr"] as const) {
  const m = CATALOGS[locale];
  const NAMES = [m.dashboard.navSave, m.dashboard.navHistory, m.dashboard.navAsk, m.dashboard.navDaily];
  const PATHS = [
    `/${locale}/dashboard`, `/${locale}/dashboard/overview`, `/${locale}/dashboard/preguntar`,
    `/${locale}/dashboard/dia-a-dia`,
  ];

  test(`${locale} phone: the tab bar is ${NAMES.join(", ")}, and each arrives`, async ({ browser }) => {
    const { context, page } = await openAs(browser, `tabs-${locale}`, PHONE);
    await page.goto(PATHS[0]);
    const tabs = page.getByRole("navigation", { name: m.dashboard.sectionsLabel }).getByRole("link");
    await expect(tabs).toHaveText(NAMES);
    // A quarter of the bar each, 44 px tall or more, the words whole.
    for (const tab of await tabs.all()) {
      const box = (await tab.boundingBox())!;
      expect(box.width).toBeGreaterThanOrEqual(390 / 4 - 1);
      expect(box.height).toBeGreaterThanOrEqual(44);
      const label = tab.locator("span");
      expect(await label.evaluate((el) => el.scrollWidth <= el.clientWidth), await tab.innerText()).toBe(true);
    }
    for (const i of [3, 2, 1, 0]) {
      await tabs.nth(i).click();
      await expect(page).toHaveURL(new RegExp(`${PATHS[i]}$`));
      await expect(tabs.nth(i)).toHaveAttribute("aria-current", "page");
      await expect(page.locator('nav [aria-current="page"]:visible')).toHaveCount(1);
    }
    // The top bar: the wordmark and the gear, nothing else. No second door to
    // uploading: the clip of the field is the one.
    const bar = page.getByRole("banner");
    await expect(bar.getByRole("link")).toHaveCount(2);
    await expect(bar.locator('a[href$="/dashboard/upload"]')).toHaveCount(0);
    await bar.getByRole("link", { name: m.dashboard.settingsLink }).click();
    await expect(page).toHaveURL(new RegExp(`/${locale}/dashboard/settings$`));
    // And from there the menu is still the way back; no tab claims this page.
    await expect(tabs).toHaveText(NAMES);
    await expect(page.locator('nav [aria-current="page"]:visible')).toHaveCount(0);
    await context.close();
  });

  // The installed app's long press: the same four, under the same names, and
  // each opens the screen its name says.
  test(`${locale} installed: the shortcuts are ${NAMES.join(", ")}`, async ({ browser }) => {
    const { context, page } = await openAs(browser, `shortcuts-${locale}`, PHONE);
    const res = await page.request.get(`/${locale}/manifest.webmanifest`);
    const manifest = (await res.json()) as {
      shortcuts: { name: string; short_name: string; description: string; url: string }[];
    };
    expect(manifest.shortcuts.map((s) => s.name)).toEqual(NAMES);
    expect(manifest.shortcuts.map((s) => s.short_name)).toEqual(NAMES);
    // A URL with no language opens in the one last used (middleware).
    await context.addCookies([{ name: "NEXT_LOCALE", value: locale, url: new URL(res.url()).origin }]);
    for (const [i, shortcut] of manifest.shortcuts.entries()) {
      expect(shortcut.description.length).toBeGreaterThan(10);
      await page.goto(shortcut.url);
      await expect(page).toHaveURL(new RegExp(`${PATHS[i]}\\?source=pwa$`));
      await expect(page.locator('nav [aria-current="page"]:visible')).toHaveText(NAMES[i]);
    }
    await context.close();
  });
}

// "Garder" is right for a note and is also what one does with a child: in a
// baby's app the first tab read as childcare (Santiago, 2026-12-15).
test("fr: the first entry is Noter", () => {
  expect(fr.dashboard.navSave).toBe("Noter");
});

// «Guardar» did not say what is done there (Santiago, 2026-12-26: «no es
// intuitivo»): the tab is the verb of its field, as French had been since the
// 15th, and the home's buttons that lead there say the same word.
test("es and en: the first entry is the verb of its field", () => {
  expect(es.dashboard.navSave).toBe("Anotar");
  expect(en.dashboard.navSave).toBe("Log");
});

const MENU_ES = [es.dashboard.navSave, es.dashboard.navHistory, es.dashboard.navAsk, es.dashboard.navDaily];

test("wide: the header is the same four, and the palette lists what the app links to", async ({ browser }) => {
  const { context, page } = await openAs(browser, "wide", WIDE);
  await page.goto("/es/dashboard");
  const menu = page.getByRole("navigation", { name: es.dashboard.sectionsLabel }).getByRole("link");
  await expect(menu).toHaveText(MENU_ES);
  await expect(menu.nth(0)).toHaveAttribute("aria-current", "page");
  await menu.nth(2).click();
  await expect(page).toHaveURL(/\/es\/dashboard\/preguntar$/);
  await expect(menu.nth(2)).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    es.agent.askGreetingWithName.replace("{name}", "Nora"));
  // No button to upload and no "Ver todo" in the corner: one door each.
  await expect(page.getByRole("banner").locator('a[href$="/dashboard/upload"]')).toHaveCount(0);
  await expect(page.getByRole("link", { name: es.agent.seeAll })).toHaveCount(0);

  // ⌘K: the four of the menu are there; a page nothing links to is not.
  await page.keyboard.press("ControlOrMeta+k");
  const palette = page.getByRole("dialog");
  await expect(palette).toBeVisible();
  for (const name of MENU_ES) {
    await expect(palette.getByText(name, { exact: true }).first(), name).toBeVisible();
  }
  for (const gone of [es.dashboard.navInsights, es.dashboard.uploadCta]) {
    await expect(palette.getByText(gone, { exact: true }), gone).toHaveCount(0);
  }
  await context.close();
});

test("Preguntar answers from her notes in one tap, and Guardar still has the conversation", async ({ browser }) => {
  const { context, page, userId, profileId } = await openAs(browser, "ask", PHONE);
  await feed(userId, profileId, 120, 2, 9);
  await feed(userId, profileId, 100, 2, 13);
  await feed(userId, profileId, 130, 1, 10);

  await page.goto("/es/dashboard/preguntar");
  await waitHydrated(page.getByTestId("ask-example-fed"));
  await page.getByTestId("ask-example-fed").click();
  const answer = page.locator('[data-testid="agent-message"][data-role="assistant"]');
  await expect(page.locator('[data-role="user"]')).toHaveText(es.showcaseAsk.fed);
  // Her numbers, per day, counted by code; the trend as a card under them.
  await expect(answer).toContainText("Tomas, últimos 7 días", { timeout: 30_000 });
  await expect(answer).toContainText("ayer: 1 toma, 130 ml");
  await expect(answer).toContainText("2 tomas, 220 ml");
  await expect(page.locator('[data-testid="trend-card"]:visible')).toHaveCount(1);
  // Still "Preguntar", and nothing of "Guardar" while she reads.
  await expect(page).toHaveURL(/\/es\/dashboard\/preguntar$/);
  await expect(page.getByTestId("record-consult")).toHaveCount(0);

  // The other tab opens its own screen clean, and the conversation is one tap
  // away on it: the thread is stored, not held by the screen she left.
  const tabs = page.getByRole("navigation", { name: es.dashboard.sectionsLabel });
  await tabs.getByRole("link", { name: es.dashboard.navSave }).click();
  await expect(page).toHaveURL(/\/es\/dashboard$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("¿Cómo está Nora?");
  await expect(page.getByTestId("record-consult")).toBeVisible();
  await expect(page.getByTestId("ask-examples")).toHaveCount(0);
  await expect(answer).toHaveCount(0);
  await page.getByTestId("continue-conversation").click();
  await expect(page.locator('[data-role="user"]')).toHaveText(es.showcaseAsk.fed);
  await expect(answer).toContainText("Tomas, últimos 7 días");

  // And a note typed on "Preguntar" is still a note: the screen invites, the
  // graph decides (the confirmation card, no model).
  await tabs.getByRole("link", { name: es.dashboard.navAsk }).click();
  await expect(page.getByTestId("ask-examples")).toBeVisible();
  await ask(page.getByPlaceholder(es.agent.askPlaceholder), "ha tomado 90 ml");
  await expect(page.getByText(/¿Lo anoto así\?/)).toBeVisible({ timeout: 30_000 });
  await context.close();
});

test("hidden, not deleted: every page that left the menu still answers", async ({ browser }) => {
  const { context, page } = await openAs(browser, "hidden", WIDE);
  for (const path of [
    "chat", "upload", "consulta", "questionnaire", "briefings", "ingestion",
    "enrichment", "enrichment/profiles", "enrichment/drugs", "enrichment/labs",
    "enrichment/trials", "enrichment/genomics", "enrichment/codes",
  ]) {
    const response = await page.goto(`/es/dashboard/${path}`);
    expect(response?.status(), path).toBe(200);
    await expect(page.getByRole("heading", { level: 1 }).first(), path).toBeVisible();
    // The menu is on every one of them, so none is a dead end.
    await expect(
      page.getByRole("navigation", { name: es.dashboard.sectionsLabel }).getByRole("link"), path,
    ).toHaveCount(4);
  }
  await context.close();
});

test("the check-in card's «Preguntar» opens Preguntar", () => {
  for (const prompt of CHECKIN_PROMPTS) {
    const cta = es.checkin[`${prompt.key}Cta`];
    if (cta === es.dashboard.navAsk) expect(prompt.href, prompt.key).toBe("/dashboard/preguntar");
  }
  expect(CHECKIN_PROMPTS.filter((p) => p.href === "/dashboard/preguntar")).toHaveLength(2);
});
