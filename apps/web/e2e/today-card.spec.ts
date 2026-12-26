import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { Pool } from "pg";

import { isoMonthsAgo, seedProfile } from "./utils/seed";
import { seedUserAndSessionCookie } from "./utils/session";

// "Hoy": what is due today (vision note 2026-10-22), computed by GET /today
// from the vaccination calendar, the observations table and the last stored
// plan, and rendered server-side. Since 2026-12-15 Guardar has one line of it,
// what is pending, and the whole card is the page that line opens
// (/dashboard/hoy): eight lines of vaccine names stood above the field. With
// nothing due there is no line at all: no empty state, no filler.

const PHONE = { width: 390, height: 844 };
// With the run's other results, not in a folder of whoever runs the suite.
const shot = (name: string) => test.info().outputPath(name);

function pgPool() {
  return new Pool({
    host: process.env.POSTGRES_HOST ?? "localhost",
    port: Number(process.env.POSTGRES_PORT ?? "5434"),
    user: process.env.POSTGRES_USER ?? "adelia",
    password: process.env.POSTGRES_PASSWORD ?? "adelia_dev",
    database: process.env.POSTGRES_DB ?? "adelia",
  });
}

const seededUserIds: string[] = [];

test.afterAll(async () => {
  if (seededUserIds.length === 0) return;
  const pool = pgPool();
  try {
    // observations, chat_sessions and profiles cascade from users.
    await pool.query(`DELETE FROM users WHERE id = ANY($1::uuid[])`, [seededUserIds]);
  } finally {
    await pool.end();
  }
});

// `day` is read in the API's zone (Europe/Madrid, agent/graph.LOCAL_TZ):
// "yesterday" is yesterday at noon there, whatever the hour the suite runs.
async function seedObservation(
  userId: string,
  profileId: string,
  value: number,
  day: "today" | "yesterday",
) {
  const at =
    day === "today"
      ? "now()"
      : "(((now() AT TIME ZONE 'Europe/Madrid')::date - 1 + time '12:00') AT TIME ZONE 'Europe/Madrid')";
  const pool = pgPool();
  try {
    await pool.query(
      `INSERT INTO observations (user_id, profile_id, kind, value, unit, text, observed_at, source)
       VALUES ($1, $2, 'temperature', $3, '°C', $4, ${at}, 'agent')`,
      [userId, profileId, value, `ha tenido ${value}`],
    );
  } finally {
    await pool.end();
  }
}

// `profileId` null is a session from before chat_sessions.profile_id (0024),
// which the card reads only while the account has a single child.
async function seedPlan(
  userId: string,
  profileId: string | null = null,
  remember = "Apunta cada toma hasta mañana",
) {
  const pool = pgPool();
  try {
    const { rows } = await pool.query(
      // chat_sessions.id and chat_messages.id have no server default (the model
      // fills them in Python), so the rows bring their own.
      `INSERT INTO chat_sessions (id, user_id, profile_id, title)
       VALUES (gen_random_uuid(), $1, $2, 'e2e') RETURNING id`,
      [userId, profileId],
    );
    const content =
      "## Hoy\n- Ofrécele el pecho más a menudo [ev_1].\n\n" +
      `## No olvides\n- ${remember} [ev_2].\n`;
    await pool.query(
      `INSERT INTO chat_messages (id, session_id, user_id, role, content)
       VALUES (gen_random_uuid(), $1, $2, 'assistant', $3)`,
      [rows[0].id, userId, content],
    );
  } finally {
    await pool.end();
  }
}

async function openAs(browser: Browser, tag: string, colorScheme: "light" | "dark") {
  const { cookie, userId } = await seedUserAndSessionCookie(
    `e2e-today-${tag}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
  );
  seededUserIds.push(userId);
  const context = await browser.newContext({
    viewport: PHONE,
    isMobile: true,
    hasTouch: true,
    colorScheme,
  });
  await context.addCookies([cookie]);
  const page = await context.newPage();
  return { context, page, userId };
}

// No sideways scroll, nothing axe calls serious, whichever of the two screens.
async function expectSound(page: Page) {
  const w = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }));
  expect(w.scrollWidth).toBe(w.clientWidth);
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.evaluate(() =>
    Promise.race([
      Promise.allSettled(document.getAnimations().map((a) => a.finished)),
      new Promise((resolve) => setTimeout(resolve, 1500)),
    ]),
  );
  const results = await new AxeBuilder({ page }).analyze();
  const blocking = results.violations.filter((v) =>
    ["serious", "critical"].includes(v.impact ?? ""),
  );
  expect(blocking.map((v) => v.id)).toEqual([]);
}

for (const scheme of ["light", "dark"] as const) {
  test(`today: one line on Guardar, and the vaccines, the reading and the plan behind it at 390px (${scheme})`, async ({
    browser,
  }) => {
    const { context, page, userId } = await openAs(browser, scheme, scheme);
    // 3 months old with no dose on record: the 2-month doses are overdue.
    const profileId = await seedProfile(userId, {
      displayName: "Nora",
      dateOfBirth: isoMonthsAgo(3),
    });
    await seedObservation(userId, profileId, 37.2, "yesterday");
    await seedObservation(userId, profileId, 37.8, "today");
    await seedPlan(userId);

    await page.goto("/es/dashboard");
    const line = page.getByRole("region", { name: "Hoy con Nora" });
    await expect(line).toBeVisible();
    await expect(line).toContainText("3 vacunas pendientes");
    await expect(line.getByRole("listitem")).toHaveCount(0);
    // One line of text, the first thing under the greeting, as wide as the
    // phone lets it and pressed anywhere on it, not only on "Ver".
    const row = (await line.boundingBox())!;
    expect(row.height).toBeLessThanOrEqual(56);
    expect(row.height).toBeGreaterThanOrEqual(44);
    expect(row.y).toBeLessThan(PHONE.height / 2);
    expect(row.x + row.width).toBeLessThanOrEqual(PHONE.width);
    await expectSound(page);
    await page.screenshot({ path: shot(`today-line-390-${scheme}.png`) });
    await expect(line.getByRole("link", { name: "Ver lo de hoy" })).toHaveCount(1);
    await line.click({ position: { x: 60, y: row.height / 2 } });
    await expect(page).toHaveURL(new RegExp(`/es/dashboard/hoy\\?profile=${profileId}$`));

    const card = page.getByTestId("today-card");
    await expect(card).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Hoy con Nora");
    const items = card.locator("li[data-kind]");
    await expect(items).toHaveCount(3);
    await expect(items.nth(0)).toContainText("Hexavalente");
    await expect(items.nth(0)).toContainText("2 meses");
    // The three the line counted, one under the other, not in a sentence.
    const doses = items.nth(0).getByRole("listitem");
    await expect(doses).toHaveCount(3);
    await expect(doses.nth(0)).toHaveText(/^Hexavalente.*1\.ª dosis$/);
    await expect(items.nth(0)).toContainText("Si está puesta, dímelo y lo apunto.");
    await expect(items.nth(1)).toHaveText("Temperatura: ayer 37,2 °C, hoy 37,8 °C.");
    await expect(items.nth(2)).toHaveText("Apunta cada toma hasta mañana.");
    const cardTop = await card.evaluate((el) => el.getBoundingClientRect().top);
    expect(cardTop).toBeLessThan(PHONE.height / 2);
    const box = await card.boundingBox();
    expect(box && box.x + box.width).toBeLessThanOrEqual(PHONE.width);
    await expectSound(page);
    await page.screenshot({ path: shot(`today-card-390-${scheme}.png`) });

    // "Si está puesta, dímelo y lo apunto": where she says it is one tap away.
    // In the page: since 2026-12-26 the first tab is called «Anotar» too.
    await page.getByRole("main").getByRole("link", { name: "Anotar", exact: true }).click();
    await expect(page).toHaveURL(/\/es\/dashboard$/);
    await expect(page.getByPlaceholder("Escribe, ej.: ha tenido 37,8")).toBeVisible();
    await context.close();
  });
}

// The longest thing the line can hold is a reminder of her plan, in her
// plan's words: it stays one line, cut, and whole on the page behind it.
test("today: a long reminder is one line on Guardar and whole behind it", async ({ browser }) => {
  const { context, page, userId } = await openAs(browser, "long", "light");
  await seedProfile(userId, { displayName: "Nora", dateOfBirth: null });
  const reminder = "Apunta cada toma y cada pañal mojado hasta mañana y llévalo a la revisión";
  await seedPlan(userId, null, reminder);
  await page.goto("/es/dashboard");
  const line = page.getByTestId("today-line");
  await expect(line).toContainText(reminder);
  const row = (await line.boundingBox())!;
  expect(row.height).toBeLessThanOrEqual(56);
  expect(row.x + row.width).toBeLessThanOrEqual(PHONE.width);
  await expectSound(page);
  await line.getByRole("link").click();
  const item = page.getByTestId("today-card").getByRole("listitem");
  await expect(item).toHaveText(`${reminder}.`);
  expect(await item.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  // No vaccine in it, so nothing to say back (in the page; the tab is «Anotar»).
  await expect(page.getByRole("main").getByRole("link", { name: "Anotar", exact: true })).toHaveCount(0);
  await context.close();
});

test("today: nothing due, no line and no page", async ({ browser }) => {
  const { context, page, userId } = await openAs(browser, "empty", "light");
  // No date of birth, no reading, no plan: nothing to say, so nothing is drawn.
  await seedProfile(userId, { displayName: "Nora", dateOfBirth: null });
  await page.goto("/es/dashboard");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByRole("region", { name: /^Hoy/ })).toHaveCount(0);
  await page.screenshot({ path: shot("today-card-390-none.png") });
  // The address typed by hand, or a child that is not hers: Guardar, not an
  // empty page and not somebody else's day.
  const stranger = await openAs(browser, "stranger", "light");
  const hers = await seedProfile(stranger.userId, {
    displayName: "Ajena",
    dateOfBirth: isoMonthsAgo(3),
  });
  await stranger.context.close();
  for (const path of ["/es/dashboard/hoy", `/es/dashboard/hoy?profile=${hers}`]) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/es\/dashboard$/);
    await expect(page.getByText("Ajena")).toHaveCount(0);
  }
  await context.close();
});

// Two children (three, to cover "nothing due"): the server draws the default
// child's line, and picking another child in the switcher asks GET /today for
// that child through the browser proxy and swaps it. Nothing is asked before
// she taps: the first render is the server's. Each line opens its own child.
test("today: switching child swaps the line for that child's day", async ({ browser }) => {
  const { context, page, userId } = await openAs(browser, "siblings", "light");
  const nora = await seedProfile(userId, { displayName: "Nora", dateOfBirth: isoMonthsAgo(3) });
  const adel = await seedProfile(userId, {
    displayName: "Adel",
    dateOfBirth: null,
    isDefault: false,
  });
  const leo = await seedProfile(userId, {
    displayName: "Leo",
    dateOfBirth: null,
    isDefault: false,
  });
  await seedObservation(userId, nora, 37.8, "today");
  await seedObservation(userId, adel, 37.5, "today");
  await seedPlan(userId, nora, "Apunta cada toma hasta mañana");
  await seedPlan(userId, adel, "Lleva el termómetro a la guardería");

  const todayCalls: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname.endsWith("/api/backend/today")) todayCalls.push(r.url());
  });
  // A first render that differs from the server's shows up as a hydration
  // error in the console (and, at worst, as the duplicated DOM of 7adb21c).
  // The production build minifies it to React errors 418, 423 and 425.
  const hydration: string[] = [];
  const HYDRATION = /hydrat|react\.dev\/errors\/(418|423|425)/i;
  page.on("console", (m) => {
    if (m.type() === "error" && HYDRATION.test(m.text())) hydration.push(m.text());
  });

  await page.goto("/es/dashboard");
  const lines = page.getByTestId("today-line");
  const details = page.getByTestId("today-card").locator("li[data-kind]");
  const nora_line = page.getByRole("region", { name: "Hoy con Nora" });
  await expect(nora_line).toBeVisible();
  await expect(nora_line).toContainText("3 vacunas pendientes");
  await page.waitForLoadState("networkidle").catch(() => {});
  expect(todayCalls).toEqual([]);
  expect(hydration).toEqual([]);

  await page.getByRole("button", { name: "Adel", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("¿Cómo está Adel?");
  const adel_line = page.getByRole("region", { name: "Hoy con Adel" });
  await expect(adel_line).toBeVisible();
  await expect(adel_line).toContainText("Lleva el termómetro a la guardería.");
  expect(todayCalls).toHaveLength(1);
  expect(new URL(todayCalls[0]).searchParams.get("profile_id")).toBe(adel);
  // One line and one greeting: the swap replaces, it never draws a second copy.
  await expect(lines).toHaveCount(1);
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  await expect(page.getByRole("region", { name: "Hoy con Nora" })).toHaveCount(0);

  await expectSound(page);
  await page.screenshot({ path: shot("today-card-390-switched.png") });

  // Nothing due for Leo: no line at all, not an empty one.
  const leoDay = page.waitForResponse((r) => r.url().includes("/api/backend/today"));
  await page.getByRole("button", { name: "Leo", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("¿Cómo está Leo?");
  expect(await (await leoDay).json()).toEqual({
    profile_id: leo, name: "Leo", line: null, items: [],
  });
  await expect(lines).toHaveCount(0);

  // And back: Nora's own day again, asked afresh.
  await page.getByRole("button", { name: "Nora", exact: true }).click();
  await expect(nora_line).toContainText("3 vacunas pendientes");
  await expect(lines).toHaveCount(1);

  // The detail is the child's whose line she tapped, every line of hers and
  // none of the other's.
  await nora_line.getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`profile=${nora}$`));
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Hoy con Nora");
  await expect(details).toHaveText([
    /Hexavalente/,
    "Temperatura: hoy 37,8 °C.",
    "Apunta cada toma hasta mañana.",
  ]);
  await page.goto(`/es/dashboard/hoy?profile=${adel}`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Hoy con Adel");
  await expect(details).toHaveText([
    "Temperatura: hoy 37,5 °C.",
    "Lleva el termómetro a la guardería.",
  ]);
  await context.close();
});
