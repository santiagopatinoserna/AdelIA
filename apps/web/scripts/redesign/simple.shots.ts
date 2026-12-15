import { test, type Browser, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { Pool } from "pg";

import { CONSENT_VERSION } from "../../lib/analytics";
import { forceKeylessDemo } from "../../e2e/utils/keyless-demo";
import { isoMonthsAgo, seedProfile } from "../../e2e/utils/seed";
import { seedUserAndSessionCookie } from "../../e2e/utils/session";

// "AdelIA simple" (docs/specs/ADELIA_SIMPLE.md) is measured, not described. For
// each screen the work touches, at 390x844, this counts what a mother with the
// baby in one arm has to read and what she can tap, and keeps the screenshot:
// the landing, the baby screen, the panel (an account and the landing's guest
// with Lucía), Historial, the save screen and the answer to the landing's first
// suggestion.
//
//   SHOTS_PHASE=before|after pnpm exec playwright test \
//     -c scripts/redesign/shots.config.ts simple.shots.ts --workers=2
//
// Unlike panel.shots.ts the shell is counted too, next to the page: the menu is
// one of the things that changes (order of work, item 4). SHOTS_OUT names the
// folder; without it the captures go where the others live.
const PHASE = process.env.SHOTS_PHASE;
if (!PHASE) throw new Error("SHOTS_PHASE=before|after is required");
const OUT = join(process.env.SHOTS_OUT ?? join(homedir(), "dev/adelia-design/shots/simple"), PHASE);
mkdirSync(OUT, { recursive: true });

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
  await pool.query("DELETE FROM documents WHERE user_id = ANY($1::uuid[])", [seeded]);
  await pool.query("DELETE FROM users WHERE id = ANY($1::uuid[])", [seeded]);
  await pool.end();
});

async function phone(browser: Browser) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    colorScheme: "light", locale: "es-ES",
  });
  // The analytics banner is its own screen state; answer it as a mother would.
  await context.addInitScript((v) => {
    try {
      localStorage.setItem("adelia-analytics-consent",
        JSON.stringify({ choice: "rejected", v, at: Date.now() }));
    } catch { /* blocked */ }
  }, CONSENT_VERSION);
  return { context, page: await context.newPage() };
}

// The first screen: what she could tap and what she would read inside 390x844,
// the page and the shell (top bar and tab bar) apart.
async function firstScreen(page: Page) {
  return page.evaluate(() => {
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const shell = (el: Element) => Boolean(el.closest("body > div header.sticky, nav.fixed"));
    const painted = (el: Element) => {
      const r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) return false;
      if (r.bottom <= 0 || r.top >= vh || r.right <= 0 || r.left >= vw) return false;
      // checkVisibility: Chrome lays out the content of a closed <details>.
      return el.checkVisibility({ visibilityProperty: true, opacityProperty: true }) &&
        !el.closest("[hidden], .sr-only");
    };
    const visible = (el: Element) => painted(el) && !el.closest("[aria-hidden='true']");
    const interactive = Array.from(document.querySelectorAll(
      "a[href], button, input:not([type=hidden]), textarea, select, summary, [role=button], [tabindex='0']",
    )).filter(visible);
    const blocks = Array.from(
      document.querySelectorAll("h1, h2, h3, h4, h5, p, li, label, summary, time, a, button"))
      .filter(visible)
      .filter((el) => (el as HTMLElement).innerText.trim().length > 0)
      // a block inside another counted block is the same block
      .filter((el, _i, all) => !all.some((o) => o !== el && o.contains(el)));
    const count = (els: Element[]) =>
      els.reduce((n, el) => n + (el as HTMLElement).innerText.trim().split(/\s+/).filter(Boolean).length, 0);
    const name = (el: Element) =>
      ((el as HTMLElement).getAttribute("aria-label") || (el as HTMLElement).innerText || el.tagName)
        .trim().replace(/\s+/g, " ").slice(0, 40);
    const page = <T extends Element>(els: T[]) => els.filter((el) => !shell(el));
    const bar = <T extends Element>(els: T[]) => els.filter((el) => shell(el));
    return {
      words: count(page(blocks)),
      elements: page(interactive).length,
      shellWords: count(bar(blocks)),
      shellElements: bar(interactive).length,
      sidewaysScroll: document.documentElement.scrollWidth > vw,
      labels: page(interactive).map(name),
      shellLabels: bar(interactive).map(name),
    };
  });
}

async function keep(page: Page, name: string) {
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(600);
  await page.screenshot({ path: join(OUT, `${name}-390.png`) });
  writeFileSync(join(OUT, `${name}.json`), JSON.stringify(await firstScreen(page), null, 1));
}

// "Preguntar" is a screen of its own since item 4 of the order of work. On a
// tree from before it the route is a 404 and nothing is kept, so the same
// script still measures a "before".
async function keepAsk(page: Page, name: string) {
  await page.goto("/es/dashboard/preguntar");
  if (await page.getByTestId("ask-examples").count()) await keep(page, name);
}

async function account(tag: string, { onboarded = true } = {}) {
  const { userId, cookie } = await seedUserAndSessionCookie(`simple-${tag}-${Date.now()}@adelia.test`);
  seeded.push(userId);
  if (!onboarded) {
    const pool = pgPool();
    await pool.query("UPDATE users SET onboarded_at = NULL WHERE id = $1", [userId]);
    await pool.end();
  }
  return { userId, cookie };
}

test("landing", async ({ browser }) => {
  const { context, page } = await phone(browser);
  await page.goto("/es");
  await page.locator("#demo-question").waitFor();
  await keep(page, "landing");
  await context.close();
});

test("the baby screen", async ({ browser }) => {
  const { cookie } = await account("alta", { onboarded: false });
  const { context, page } = await phone(browser);
  await context.addCookies([cookie]);
  await page.goto("/es/dashboard");
  await page.waitForURL(/\/es\/onboarding$/);
  await page.locator("#baby-name").waitFor();
  await keep(page, "alta");
  // The same screen with what she measured at birth unfolded (order of work,
  // item 2): the state of the mother who has the discharge report at hand.
  const birth = page.getByTestId("birth-fields").locator("summary");
  if (await birth.count()) {
    await birth.click();
    await keep(page, "alta-al-nacer");
  }
  await context.close();
});

test("the panel, Historial and the save screen of an account", async ({ browser }) => {
  const { userId, cookie } = await account("cuenta");
  const profileId = await seedProfile(userId, { displayName: "Nora", dateOfBirth: isoMonthsAgo(7) });
  const pool = pgPool();
  // What a confirmed card stores: three feeds and a temperature today, a weight yesterday.
  for (const [kind, value, unit, ago] of [
    ["feed", 120, "ml", "1 hour"], ["feed", 110, "ml", "4 hours"], ["feed", 130, "ml", "7 hours"],
    ["temperature", 37.4, "°C", "2 hours"], ["weight", 7.9, "kg", "26 hours"],
  ] as const) {
    await pool.query(
      `INSERT INTO observations (user_id, profile_id, kind, value, unit, text, observed_at, source)
       VALUES ($1, $2, $3, $4, $5, 'medida', now() - $6::interval, 'agent')`,
      [userId, profileId, kind, value, unit, ago]);
  }
  await pool.query(
    `INSERT INTO documents (id, user_id, profile_id, source, mime_type, s3_key, raw_text, processed_at)
     VALUES (gen_random_uuid(), $1, $2, 'web', 'application/pdf', $3, 'Informe de prueba.', now())`,
    [userId, profileId, `users/${userId}/00000000-0000-0000-0000-000000000000-revision-6-meses.pdf`]);
  await pool.end();

  const { context, page } = await phone(browser);
  await context.addCookies([cookie]);
  await page.goto("/es/dashboard");
  await page.getByTestId("agent-canvas").waitFor();
  await keep(page, "panel-cuenta");
  await keepAsk(page, "preguntar-cuenta");
  await page.goto("/es/dashboard/overview");
  await page.locator("h1").first().waitFor();
  await keep(page, "historial");
  // The upload page, which the tab bar called "Subir" until item 4.
  await page.goto("/es/dashboard/upload");
  await page.locator("h1").first().waitFor();
  await keep(page, "guardar");
  await context.close();
});

test("the panel of the landing's guest, with Lucía", async ({ browser }) => {
  const { context, page } = await phone(browser);
  await page.goto("/es");
  await page.getByTestId("landing-record").click();
  await page.waitForURL(/\/dashboard\/consulta\/grabar/, { timeout: 30_000 });
  await page.goto("/es/dashboard");
  await page.getByTestId("agent-canvas").waitFor();
  await keep(page, "panel-invitada");
  await keepAsk(page, "preguntar-invitada");
  await page.goto("/es/dashboard/overview");
  await page.locator("h1").first().waitFor();
  await keep(page, "historial-invitada");
  // Erase the guest the way she would (GDPR art. 17): a guest row is an account.
  const id = await page.evaluate(async () => {
    const s = await fetch("/api/auth/session").then((r) => r.json());
    return s?.user?.id as string | undefined;
  });
  if (id) seeded.push(id);
  await context.close();
});

// Item 5 of the order of work: the landing's first suggestion asks Lucía's
// week of notes back. Kept twice: answered in the guest's panel (the main
// path) and drawn by the landing itself when no guest space can be opened.
// On a tree from before it no trend card arrives and nothing is kept.
test("the landing's first suggestion, answered from Lucía's week", async ({ browser }) => {
  const first = '[data-testid="demo-ask"] ul button';
  const guest = await phone(browser);
  await guest.page.goto("/es");
  await guest.page.locator("#demo-question").waitFor();
  await guest.page.waitForLoadState("networkidle").catch(() => {});
  await guest.page.locator(first).first().click();
  await guest.page.waitForURL(/\/dashboard\/?$/, { timeout: 30_000 });
  const id = await guest.page.evaluate(async () => {
    const s = await fetch("/api/auth/session").then((r) => r.json());
    return s?.user?.id as string | undefined;
  });
  if (id) seeded.push(id);
  const drawn = (page: Page) =>
    page.getByTestId("trend-card").waitFor({ timeout: 20_000 }).then(() => true, () => false);
  if (await drawn(guest.page)) {
    await keep(guest.page, "respuesta-invitada");
    await guest.page.screenshot({ path: join(OUT, "respuesta-invitada-entera-390.png"), fullPage: true });
  }
  await guest.context.close();

  const keyless = await phone(browser);
  await forceKeylessDemo(keyless.page);
  await keyless.page.goto("/es");
  await keyless.page.locator("#demo-question").waitFor();
  await keyless.page.waitForLoadState("networkidle").catch(() => {});
  await keyless.page.locator(first).first().click();
  if (await drawn(keyless.page)) {
    await keep(keyless.page, "landing-respuesta");
    await keyless.page.screenshot({ path: join(OUT, "landing-respuesta-entera-390.png"), fullPage: true });
  }
  await keyless.context.close();
});
