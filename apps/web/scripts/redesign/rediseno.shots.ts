import { test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { Pool } from "pg";

import { CONSENT_VERSION } from "../../lib/analytics";
import { isoMonthsAgo, seedProfile } from "../../e2e/utils/seed";
import { seedUserAndSessionCookie } from "../../e2e/utils/session";

// The December redesign (docs/specs/REDISENO_2026-12.md), judged on pictures:
// the six screens a parent meets (the landing, signing in and the baby screen,
// Guardar, Día a día, Historial, Preguntar) at 390x844 and 1440x900, light and
// dark, in Spanish, each as its first screen and whole. The landing and Día a
// día also in English and French at 390, where a longer word is what breaks a
// row.
//
//   SHOTS_PHASE=before|after SHOTS_OUT=<folder> pnpm exec playwright test \
//     -c scripts/redesign/shots.config.ts rediseno.shots.ts --workers=2
//
// The account is Nora, seven months old, with three feeds and a temperature
// today, a weight yesterday, one report, four lines of her list ticked and two
// reminders: the state of a parent who has used it for a week, so no screen
// is judged on its empty state alone.
const PHASE = process.env.SHOTS_PHASE;
if (!PHASE) throw new Error("SHOTS_PHASE=before|after is required");
const OUT = join(
  process.env.SHOTS_OUT ?? join(homedir(), ".hermes-personal/adelia_capturas/rediseno_26dic"),
  PHASE,
);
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

type Size = { name: string; width: number; height: number; mobile: boolean };
const PHONE: Size = { name: "390", width: 390, height: 844, mobile: true };
const DESKTOP: Size = { name: "1440", width: 1440, height: 900, mobile: false };
type Scheme = "light" | "dark";

async function open(browser: Browser, size: Size, scheme: Scheme, locale = "es-ES") {
  const context = await browser.newContext({
    viewport: { width: size.width, height: size.height },
    deviceScaleFactor: size.mobile ? 2 : 1,
    isMobile: size.mobile,
    hasTouch: size.mobile,
    colorScheme: scheme,
    locale,
    reducedMotion: "reduce",
  });
  // The analytics banner is its own state; answered as a parent would.
  await context.addInitScript((v) => {
    try {
      localStorage.setItem(
        "adelia-analytics-consent", JSON.stringify({ choice: "rejected", v, at: Date.now() }),
      );
    } catch {
      /* blocked */
    }
  }, CONSENT_VERSION);
  return context;
}

async function keep(page: Page, name: string, { whole = true } = {}) {
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(500);
  await page.screenshot({ path: join(OUT, `${name}.png`) });
  if (whole) await page.screenshot({ path: join(OUT, `${name}-entera.png`), fullPage: true });
}

async function account(tag: string, { onboarded = true } = {}) {
  const { userId, cookie } = await seedUserAndSessionCookie(
    `rediseno-${tag}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}@adelia.test`,
  );
  seeded.push(userId);
  if (!onboarded) {
    const pool = pgPool();
    await pool.query("UPDATE users SET onboarded_at = NULL WHERE id = $1", [userId]);
    await pool.end();
  }
  return { userId, cookie };
}

// A week of use: notes, a report, ticks and reminders, written the way the
// app writes them (rows for what an agent card stores, the API for the rest).
async function nora(context: BrowserContext, userId: string, base: string) {
  const profileId = await seedProfile(userId, {
    displayName: "Nora", dateOfBirth: isoMonthsAgo(7),
  });
  const pool = pgPool();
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
    `INSERT INTO documents
       (id, user_id, profile_id, source, mime_type, s3_key, raw_text, processed_at)
     VALUES (gen_random_uuid(), $1, $2, 'web', 'application/pdf', $3, 'Informe de prueba.', now())`,
    [userId, profileId,
      `users/${userId}/00000000-0000-0000-0000-000000000000-revision-6-meses.pdf`]);
  await pool.end();
  const api = (path: string) => `${base}/api/backend${path}`;
  const res = await context.request.get(api(`/daily?locale=es&profile_id=${profileId}`));
  const day = await res.json();
  for (const item of (day.reached?.items ?? []).slice(0, 4)) {
    await context.request.post(api("/daily/milestones"), {
      data: { profile_id: profileId, id: item.id, done: true, locale: "es" },
    });
  }
  for (const [text, time, repeat] of [
    ["Vitamina D", "09:00", "daily"], ["Llamar a la pediatra para la revisión", null, "once"],
  ] as const) {
    await context.request.post(api("/daily/reminders"), {
      data: { profile_id: profileId, text, time, repeat, locale: "es" },
    });
  }
  return profileId;
}

const BASE = process.env.E2E_BASE_URL ?? "http://localhost:3001";

for (const size of [PHONE, DESKTOP]) {
  for (const scheme of ["light", "dark"] as const) {
    const tag = `${size.name}-${scheme === "light" ? "claro" : "oscuro"}`;

    test(`public screens ${tag}`, async ({ browser }) => {
      const context = await open(browser, size, scheme);
      const page = await context.newPage();
      await page.goto("/es");
      await page.locator("#demo-question").waitFor();
      await keep(page, `portada-${tag}`);
      await page.goto("/es/signin");
      await page.locator("input[type=email]").first().waitFor();
      await keep(page, `entrar-${tag}`, { whole: false });
      await context.close();
    });

    test(`the baby screen ${tag}`, async ({ browser }) => {
      const { cookie } = await account(`alta-${tag}`, { onboarded: false });
      const context = await open(browser, size, scheme);
      await context.addCookies([cookie]);
      const page = await context.newPage();
      await page.goto("/es/dashboard");
      await page.waitForURL(/\/es\/onboarding$/);
      await page.locator("#baby-name").waitFor();
      await keep(page, `alta-${tag}`);
      await context.close();
    });

    test(`the screens of an account ${tag}`, async ({ browser }) => {
      const { userId, cookie } = await account(`cuenta-${tag}`);
      const context = await open(browser, size, scheme);
      await context.addCookies([cookie]);
      await nora(context, userId, BASE);
      const page = await context.newPage();
      await page.goto("/es/dashboard");
      await page.getByTestId("agent-canvas").waitFor();
      await keep(page, `guardar-${tag}`, { whole: false });
      await page.goto("/es/dashboard/dia-a-dia");
      await page.getByTestId("daily-todo").waitFor();
      await keep(page, `dia-a-dia-${tag}`);
      await page.goto("/es/dashboard/overview");
      await page.locator("h1").first().waitFor();
      await keep(page, `historial-${tag}`);
      await page.goto("/es/dashboard/preguntar");
      await page.getByTestId("agent-canvas").waitFor();
      await keep(page, `preguntar-${tag}`, { whole: false });
      await context.close();
    });
  }
}

// A longer word is what breaks a row: the landing and Día a día in English and
// French, on a phone, in light.
for (const locale of ["en", "fr"] as const) {
  test(`landing and Día a día in ${locale}`, async ({ browser }) => {
    const context = await open(browser, PHONE, "light", locale === "en" ? "en-GB" : "fr-FR");
    const page = await context.newPage();
    await page.goto(`/${locale}`);
    await page.locator("#demo-question").waitFor();
    await keep(page, `portada-390-claro-${locale}`);
    const { userId, cookie } = await account(`idioma-${locale}`);
    await context.addCookies([cookie]);
    await nora(context, userId, BASE);
    await page.goto(`/${locale}/dashboard/dia-a-dia`);
    await page.getByTestId("daily-todo").waitFor();
    await keep(page, `dia-a-dia-390-claro-${locale}`);
    await context.close();
  });
}
