import { randomUUID } from "node:crypto";

import { expect, test, type Browser } from "@playwright/test";
import { Pool } from "pg";

import es from "../messages/es.json";
import { waitHydrated } from "./utils/ask";
import { seedProfile } from "./utils/seed";
import { seedUserAndSessionCookie } from "./utils/session";

// Historial is her child's record, month by month (GET /history, 2026-11-25):
// what she noted, her documents and her recordings in one list, by day, back
// to the month the child was born (docs/specs/ADELIA_SIMPLE.md). It listed the
// account's documents only: a note she confirmed in the panel came back through
// a question and nowhere else, and with notes and no document the page still
// said "Bienvenida a AdelIA, sube tu primer informe" (QA 2026-11-12). Against
// the real API, no mocks.

const PHONE = { width: 390, height: 844 };
const BORN = "2026-07-10";
const ZONE = "Europe/Madrid";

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
    // observations and profiles cascade from users; documents do not.
    await pool.query(`DELETE FROM documents WHERE user_id = ANY($1::uuid[])`, [seededUserIds]);
    await pool.query(`DELETE FROM users WHERE id = ANY($1::uuid[])`, [seededUserIds]);
  } finally {
    await pool.end();
  }
});

async function sql(text: string, values: unknown[]) {
  const pool = pgPool();
  try {
    return (await pool.query(text, values)).rows;
  } finally {
    await pool.end();
  }
}

// A reading an hour ago, with its hour, as the panel stores a confirmed card.
const noteAnHourAgo = (userId: string, profileId: string, kind: string, value: number,
  unit: string) => sql(
  `INSERT INTO observations (user_id, profile_id, kind, value, unit, text, observed_at, source)
   VALUES ($1, $2, $3, $4, $5, 'e2e', now() - interval '1 hour', 'agent')`,
  [userId, profileId, kind, value, unit],
);

async function openAs(browser: Browser, tag: string) {
  const { cookie, userId } = await seedUserAndSessionCookie(
    `e2e-historial-${tag}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
  );
  seededUserIds.push(userId);
  const context = await browser.newContext({ viewport: PHONE, isMobile: true, hasTouch: true });
  await context.addCookies([cookie]);
  return { context, page: await context.newPage(), userId };
}

// «Sube el último informe de tu bebé…» asks for the first one (2026-12-15).
test("with a report in it, Historial does not ask her to upload one", async ({ browser }) => {
  const { context, page, userId } = await openAs(browser, "checkin");
  const nora = await seedProfile(userId, { displayName: "Nora", dateOfBirth: BORN });
  await noteAnHourAgo(userId, nora, "feed", 120, "ml");
  const main = page.getByRole("main");
  // Notes and no document: there is something to ask for.
  await page.goto("/es/dashboard/overview");
  await expect(main.getByText(es.checkin.upload)).toBeVisible();

  // One from months ago is not on the month she sees, and it counts.
  await sql(
    `INSERT INTO documents (id, user_id, profile_id, source, mime_type, s3_key, raw_text, processed_at, created_at)
     VALUES (gen_random_uuid(), $1, $2, 'web', 'application/pdf', $3, 'texto', now(), $4::date + time '12:00')`,
    [userId, nora, `users/${userId}/${randomUUID()}-cartilla.pdf`, BORN],
  );
  await page.reload();
  await expect(main.getByText("Toma: 120 ml")).toBeVisible();
  await expect(main).not.toContainText("cartilla.pdf");
  await expect(main.getByText(es.checkin.upload)).toHaveCount(0);
  await expect(main.getByRole("link", { name: es.checkin.uploadCta, exact: true })).toHaveCount(0);
  // Its turn goes to the next one, and dismissing that one still works.
  await expect(main.getByText(es.checkin.weight)).toBeVisible();
  await waitHydrated(main.getByRole("button", { name: es.checkin.dismiss }));
  await main.getByRole("button", { name: es.checkin.dismiss }).click();
  await page.reload();
  await expect(main.getByText("Toma: 120 ml")).toBeVisible();
  await expect(main.getByRole("button", { name: es.checkin.dismiss })).toHaveCount(0);
  await context.close();
});

// The guest's Lucía comes with her reports (services/guest).
test("the guest is not asked for a report either", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await page.goto("/es");
  await page.getByTestId("landing-record").click();
  await expect(page).toHaveURL(/\/es\/dashboard\/consulta\/grabar/, NAVIGATION);
  await page.goto("/es/dashboard/overview");
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Historial de Lucía");
  await expect(main.getByText(es.checkin.upload)).toHaveCount(0);
});

const ymd = (d: Date) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: ZONE, year: "numeric", month: "2-digit", day: "2-digit" })
    .format(d);
const dayTitle = (day: string) =>
  new Intl.DateTimeFormat("es", { dateStyle: "long", timeZone: "UTC" })
    .format(new Date(`${day}T12:00:00Z`));
// A tap that renders a page on the server: under the full suite's three workers
// that can take more than Playwright's 5 s, as other specs allow for
// (diary.spec 20 s, guest-journey 30 s). The month links are plain links: the
// soft navigation they replaced fetched its page and never committed, 6 taps
// of 8 (see the page).
const NAVIGATION = { timeout: 30_000 };
const monthName = (ym: string) =>
  new Intl.DateTimeFormat("es", { month: "short", year: "numeric", timeZone: "UTC" })
    .format(new Date(`${ym}-15T12:00:00Z`));

test("Historial lists her notes and documents by day, back to the month she was born", async ({
  browser,
}) => {
  const { context, page, userId } = await openAs(browser, "record");
  const nora = await seedProfile(userId, { displayName: "Nora", dateOfBirth: BORN });
  const adel = await seedProfile(userId, { displayName: "Adel", dateOfBirth: BORN, isDefault: false });
  await noteAnHourAgo(userId, nora, "feed", 120, "ml");
  await noteAnHourAgo(userId, adel, "temperature", 39, "°C");
  // «Al nacer pesó 3,2 kg»: the day she was born, no hour (agent/record, timed false).
  await sql(
    `INSERT INTO observations (user_id, profile_id, kind, value, unit, text, observed_at, timed, source)
     VALUES ($1, $2, 'weight', 3.2, 'kg', 'al nacer pesó 3,2 kg',
             ($3::date + time '12:00') AT TIME ZONE 'Europe/Madrid', false, 'agent')`,
    [userId, nora, BORN],
  );
  const [doc] = await sql(
    `INSERT INTO documents (id, user_id, profile_id, source, mime_type, s3_key, raw_text, processed_at, created_at)
     VALUES (gen_random_uuid(), $1, $2, 'web', 'application/pdf', $3, 'texto', now(), now() - interval '1 hour')
     RETURNING id`,
    [userId, nora, `users/${userId}/${randomUUID()}-analitica.pdf`],
  );

  await page.goto("/es/dashboard/overview");
  const main = page.getByRole("main");
  // Whose record: the default child, by name.
  await expect(main.getByRole("heading", { level: 1 })).toHaveText(
    es.dashboard.historyTitle.replace("{name}", "Nora"),
  );
  await expect(main).not.toContainText(es.dashboard.welcomeTitle);

  // Today: the feed with its hour, in the card's words, and the report.
  const today = main.getByRole("region", { name: dayTitle(ymd(new Date(Date.now() - 3600_000))) });
  await expect(today.getByRole("listitem").filter({ hasText: "Toma: 120 ml" }))
    .toHaveText(/^\d{2}:\d{2}Toma: 120 ml$/);
  const report = today.locator(`a[href="/es/dashboard/documents/${doc.id}"]`);
  await expect(report).toContainText("analitica.pdf");
  // Her sibling's fever is Adel's, not Nora's.
  await expect(main).not.toContainText("39 °C");

  // From the document, "Historial" leads back here (it led to the home).
  await report.click();
  await expect(page).toHaveURL(new RegExp(`/es/dashboard/documents/${doc.id}$`), NAVIGATION);
  await page.getByRole("main").getByRole("link", { name: es.dashboard.title, exact: true }).click();
  await expect(page).toHaveURL(/\/es\/dashboard\/overview$/, NAVIGATION);

  // The months that hold something: this one, current, and the month she was born.
  const months = main.getByRole("navigation", { name: es.dashboard.monthsLabel });
  const links = months.getByRole("link");
  await expect(links).toHaveCount(2);
  await expect(links.first()).toHaveAttribute("aria-current", "page");
  const born = links.last();
  await expect(born).toHaveText(monthName(BORN.slice(0, 7)));
  await born.click();
  await expect(page).toHaveURL(
    new RegExp(`/es/dashboard/overview\\?month=${BORN.slice(0, 7)}$`), NAVIGATION,
  );
  const birthDay = main.getByRole("region", { name: dayTitle(BORN) });
  // The day she named and no hour she never gave.
  await expect(birthDay.getByRole("listitem")).toHaveText(["Peso: 3,2 kg"]);
  await expect(birthDay.locator("time")).toHaveCount(0);
  await expect(months.getByRole("link", { name: monthName(BORN.slice(0, 7)) }))
    .toHaveAttribute("aria-current", "page");

  const w = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }));
  expect(w.scrollWidth, "Historial scrolls sideways").toBe(w.clientWidth);
  await context.close();
});

test("a note alone is a record: Historial shows it, not the first-run welcome", async ({
  browser,
}) => {
  const { context, page, userId } = await openAs(browser, "note-only");
  const nora = await seedProfile(userId, { displayName: "Nora", dateOfBirth: BORN });
  await noteAnHourAgo(userId, nora, "temperature", 37.8, "°C");

  await page.goto("/es/dashboard/overview");
  const main = page.getByRole("main");
  await expect(main.getByRole("listitem").filter({ hasText: "Temperatura: 37,8 °C" }))
    .toBeVisible();
  await expect(main).not.toContainText(es.dashboard.welcomeTitle);
  // A single month needs no row of months.
  await expect(main.getByRole("navigation", { name: es.dashboard.monthsLabel })).toHaveCount(0);
  await context.close();
});

// With a newborn as the default child the page was his alone: nothing noted
// yet, so it greeted a mother of two as a first run and left no way to her
// older child's record (review of #86, 2026-12-14).
test("with two children Historial says whose it is and lets her change it", async ({ browser }) => {
  const { context, page, userId } = await openAs(browser, "siblings");
  const nora = await seedProfile(userId, { displayName: "Nora", dateOfBirth: BORN, isDefault: false });
  const leo = await seedProfile(userId, { displayName: "Leo", dateOfBirth: ymd(new Date()) });
  await noteAnHourAgo(userId, nora, "feed", 120, "ml");
  await sql(
    `INSERT INTO observations (user_id, profile_id, kind, value, unit, text, observed_at, timed, source)
     VALUES ($1, $2, 'weight', 3.2, 'kg', 'al nacer pesó 3,2 kg',
             ($3::date + time '12:00') AT TIME ZONE 'Europe/Madrid', false, 'agent')`,
    [userId, nora, BORN],
  );

  await page.goto("/es/dashboard/overview");
  const main = page.getByRole("main");
  const title = main.getByRole("heading", { level: 1 });
  // Leo's record, empty, and said so: not "Bienvenida a AdelIA".
  await expect(title).toHaveText(es.dashboard.historyTitle.replace("{name}", "Leo"));
  await expect(main).not.toContainText(es.dashboard.welcomeTitle);
  await expect(main).toContainText(es.dashboard.monthEmpty);
  await expect(main).not.toContainText("120 ml");
  const children = main.getByRole("navigation", { name: es.dashboard.childrenLabel });
  // In the order she added them, whoever the default is.
  await expect(children.getByRole("link")).toHaveText(["Nora", "Leo"]);
  await expect(children.getByRole("link", { name: "Leo" })).toHaveAttribute("aria-current", "page");
  await expect(children.getByRole("link", { name: "Nora" })).not.toHaveAttribute("aria-current");

  const pickNora = children.getByRole("link", { name: "Nora" });
  await waitHydrated(pickNora);
  await pickNora.click();
  await expect(page).toHaveURL(new RegExp(`/es/dashboard/overview\\?profile=${nora}$`), NAVIGATION);
  await expect(title).toHaveText(es.dashboard.historyTitle.replace("{name}", "Nora"));
  await expect(main.getByRole("listitem").filter({ hasText: "Toma: 120 ml" })).toBeVisible();
  await expect(children.getByRole("link")).toHaveText(["Nora", "Leo"]);
  await expect(children.getByRole("link", { name: "Nora" })).toHaveAttribute("aria-current", "page");

  // A month of hers stays hers.
  const months = main.getByRole("navigation", { name: es.dashboard.monthsLabel });
  await months.getByRole("link").last().click();
  await expect(page).toHaveURL(
    new RegExp(`/es/dashboard/overview\\?month=${BORN.slice(0, 7)}&profile=${nora}$`), NAVIGATION,
  );
  await expect(title).toHaveText(es.dashboard.historyTitle.replace("{name}", "Nora"));
  await expect(main.getByRole("region", { name: dayTitle(BORN) }).getByRole("listitem"))
    .toHaveText(["Peso: 3,2 kg"]);

  // Her pick is the account's default child now: the plain address is Nora's.
  const [row] = await sql(`SELECT id FROM profiles WHERE user_id = $1 AND is_default`, [userId]);
  expect(row.id).toBe(nora);
  expect(row.id).not.toBe(leo);
  await page.goto("/es/dashboard/overview");
  await expect(title).toHaveText(es.dashboard.historyTitle.replace("{name}", "Nora"));

  // A child that is not hers, typed into the address, is no child at all.
  await page.goto(`/es/dashboard/overview?profile=${randomUUID()}`);
  await expect(page).toHaveURL(/\/es\/dashboard\/overview$/, NAVIGATION);
  await expect(title).toHaveText(es.dashboard.historyTitle.replace("{name}", "Nora"));
  await context.close();
});

// The page turned any failed read into "no record", and a mother with months
// of notes was told "Bienvenida a AdelIA, sube tu primer informe" whenever the
// API could not answer. Here the API refuses every call (the account's row is
// gone while her session cookie is still good), and the page must say that
// something failed, not that she has nothing.
test("a record that cannot be read is an error, never the first-run welcome", async ({ browser }) => {
  const { context, page, userId } = await openAs(browser, "unreadable");
  const nora = await seedProfile(userId, { displayName: "Nora", dateOfBirth: BORN });
  await noteAnHourAgo(userId, nora, "feed", 120, "ml");
  await page.goto("/es/dashboard/overview");
  await expect(page.getByRole("main").getByRole("listitem").filter({ hasText: "Toma: 120 ml" }))
    .toBeVisible();

  await sql(`DELETE FROM users WHERE id = $1`, [userId]);
  await page.goto("/es/dashboard/overview");
  await expect(page.getByRole("heading", { level: 1, name: es.common.errorTitle })).toBeVisible();
  await expect(page.getByRole("button", { name: es.common.retry })).toBeVisible();
  await expect(page.locator("body")).not.toContainText(es.dashboard.welcomeTitle);
  await context.close();
});

// Her pick used to be stored by the home's chips only. A visit recorded for
// Leo from the recorder's own selector was missing from the Historial she
// opened next, which was still Nora's (review of #86, 2026-12-14).
test("the child she picks in the recorder is the one Historial opens on", async ({ browser }) => {
  const { context, page, userId } = await openAs(browser, "recorder-pick");
  await seedProfile(userId, { displayName: "Nora", dateOfBirth: BORN });
  const leo = await seedProfile(userId, { displayName: "Leo", dateOfBirth: BORN, isDefault: false });

  await page.goto("/es/dashboard/consulta/grabar");
  const whose = page.getByRole("combobox", { name: es.consulta.record.profileLabel });
  await waitHydrated(whose);
  await whose.selectOption({ label: "Leo" });
  await expect
    .poll(async () =>
      (await sql(`SELECT id FROM profiles WHERE user_id = $1 AND is_default`, [userId]))[0]?.id)
    .toBe(leo);

  await page.goto("/es/dashboard/overview");
  await expect(page.getByRole("main").getByRole("heading", { level: 1 })).toHaveText(
    es.dashboard.historyTitle.replace("{name}", "Leo"),
  );
  await context.close();
});
