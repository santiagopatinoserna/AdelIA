import { test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { Pool } from "pg";

import { CONSENT_VERSION } from "../../lib/analytics";
import { isoMonthsAgo, seedProfile } from "../../e2e/utils/seed";
import { seedUserAndSessionCookie } from "../../e2e/utils/session";

// «Hay que leer demasiado» (Santiago, 2026-12-26): every screen a parent meets,
// counted in words and measured in height, before and after the cut
// (docs/specs/MENOS_LEER_2026-12.md). The same account and the same seed as
// rediseno.shots.ts, plus Ajustes, so the two columns of the table are the same
// screens in the same state.
//
//   SHOTS_PHASE=antes|despues SHOTS_OUT=<folder> pnpm exec playwright test \
//     -c scripts/redesign/shots.config.ts menosleer.shots.ts --workers=2
//
// A word counts when a parent can see it: a run of non-space characters whose
// box has a size and is not clipped to a pixel (the sr-only labels), plus the
// placeholder of an empty field and the chosen option of a select. «First
// screen» is a word whose box crosses the first 844 (or 900) px; «page» is
// every such word wherever it is. Height is the document's, in CSS px.
const PHASE = process.env.SHOTS_PHASE;
if (!PHASE) throw new Error("SHOTS_PHASE=antes|despues is required");
const OUT = join(
  process.env.SHOTS_OUT ?? join(homedir(), ".hermes-personal/adelia_capturas/menos_leer_26dic"),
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

type Count = { first: number; page: number; height: number };

// Runs in the page: see the header for what counts as a word.
function countWords(): Count {
  const clipped = (el: Element | null): boolean => {
    for (let node = el; node && node !== document.body; node = node.parentElement) {
      const r = node.getBoundingClientRect();
      const s = getComputedStyle(node);
      if (r.width <= 1 && r.height <= 1 && s.overflow === "hidden") return true;
    }
    return false;
  };
  const visible = (el: Element | null) =>
    !!el && el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && !clipped(el);
  const fold = window.innerHeight;
  let first = 0;
  let page = 0;
  const add = (rect: DOMRect) => {
    if (rect.width <= 0 || rect.height <= 0) return;
    page += 1;
    if (rect.top < fold && rect.bottom > 0) first += 1;
  };
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    if (!parent || ["SCRIPT", "STYLE", "NOSCRIPT", "OPTION", "TEMPLATE"].includes(parent.tagName)) {
      continue;
    }
    if (!visible(parent)) continue;
    const text = node.textContent ?? "";
    for (const m of text.matchAll(/[^\s·|/→]+/g)) {
      if (!/[\p{L}\p{N}]/u.test(m[0])) continue;
      range.setStart(node, m.index);
      range.setEnd(node, m.index + m[0].length);
      add(range.getBoundingClientRect());
    }
  }
  const fieldWords = (el: Element, text: string) => {
    if (!visible(el)) return;
    const rect = el.getBoundingClientRect();
    for (const w of text.split(/\s+/)) if (/[\p{L}\p{N}]/u.test(w)) add(rect);
  };
  for (const el of document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>(
    "input[placeholder], textarea[placeholder]",
  )) {
    if (!el.value) fieldWords(el, el.placeholder);
  }
  for (const el of document.querySelectorAll<HTMLSelectElement>("select")) {
    fieldWords(el, el.selectedOptions[0]?.textContent ?? "");
  }
  return { first, page, height: document.documentElement.scrollHeight };
}

const counts: Record<string, Count> = {};

async function keep(page: Page, name: string, { whole = true } = {}) {
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(600);
  await page.evaluate(() => window.scrollTo(0, 0));
  counts[name] = await page.evaluate(countWords);
  await page.screenshot({ path: join(OUT, `${name}.png`) });
  // The fixed bottom bar would be painted once, halfway down a whole page.
  if (whole) {
    await page.screenshot({
      path: join(OUT, `${name}-entera.png`),
      fullPage: true,
      style: "nav.fixed.bottom-0 { visibility: hidden !important; }",
    });
  }
}

test.afterEach(async ({}, info) => {
  if (Object.keys(counts).length === 0) return;
  const file = join(OUT, `cuentas-${info.title.replace(/\W+/g, "-")}.json`);
  writeFileSync(file, JSON.stringify(counts, null, 2));
  for (const key of Object.keys(counts)) delete counts[key];
});

async function account(tag: string, { onboarded = true } = {}) {
  const { userId, cookie } = await seedUserAndSessionCookie(
    `menosleer-${tag}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}@adelia.test`,
  );
  seeded.push(userId);
  if (!onboarded) {
    const pool = pgPool();
    await pool.query("UPDATE users SET onboarded_at = NULL WHERE id = $1", [userId]);
    await pool.end();
  }
  return { userId, cookie };
}

// Nora, seven months, a week of use: rediseno.shots.ts's seed, unchanged.
async function nora(context: BrowserContext, userId: string, base: string, locale = "es") {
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
  const res = await context.request.get(api(`/daily?locale=${locale}&profile_id=${profileId}`));
  const day = await res.json();
  for (const item of (day.reached?.items ?? []).slice(0, 4)) {
    await context.request.post(api("/daily/milestones"), {
      data: { profile_id: profileId, id: item.id, done: true, locale },
    });
  }
  for (const [text, time, repeat] of [
    ["Vitamina D", "09:00", "daily"], ["Llamar a la pediatra para la revisión", null, "once"],
  ] as const) {
    await context.request.post(api("/daily/reminders"), {
      data: { profile_id: profileId, text, time, repeat, locale },
    });
  }
  return profileId;
}

const BASE = process.env.E2E_BASE_URL ?? "http://localhost:3001";

for (const size of [PHONE, DESKTOP]) {
  for (const scheme of ["light", "dark"] as const) {
    const tag = `${size.name}-${scheme === "light" ? "claro" : "oscuro"}`;

    test(`public ${tag}`, async ({ browser }) => {
      const context = await open(browser, size, scheme);
      const page = await context.newPage();
      await page.goto("/es");
      await page.locator("#demo-question").waitFor();
      await keep(page, `portada-${tag}`);
      await page.goto("/es/signin");
      await page.locator("input[type=email]").first().waitFor();
      await keep(page, `entrar-${tag}`);
      await context.close();
    });

    test(`alta ${tag}`, async ({ browser }) => {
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

    test(`account ${tag}`, async ({ browser }) => {
      const { userId, cookie } = await account(`cuenta-${tag}`);
      const context = await open(browser, size, scheme);
      await context.addCookies([cookie]);
      await nora(context, userId, BASE);
      const page = await context.newPage();
      await page.goto("/es/dashboard");
      await page.getByTestId("agent-canvas").waitFor();
      await keep(page, `guardar-${tag}`);
      await page.goto("/es/dashboard/dia-a-dia");
      await page.getByTestId("daily-todo").waitFor();
      await keep(page, `dia-a-dia-${tag}`);
      await page.goto("/es/dashboard/overview");
      await page.locator("h1").first().waitFor();
      await keep(page, `historial-${tag}`);
      await page.goto("/es/dashboard/preguntar");
      await page.getByTestId("agent-canvas").waitFor();
      await keep(page, `preguntar-${tag}`);
      await page.goto("/es/dashboard/settings");
      await page.locator("h1").first().waitFor();
      await keep(page, `ajustes-${tag}`);
      await context.close();
    });
  }
}

// A longer word is what breaks a row: the landing and Día a día in English and
// French, on a phone, in light.
for (const locale of ["en", "fr"] as const) {
  test(`landing and daily ${locale}`, async ({ browser }) => {
    const context = await open(browser, PHONE, "light", locale === "en" ? "en-GB" : "fr-FR");
    const page = await context.newPage();
    await page.goto(`/${locale}`);
    await page.locator("#demo-question").waitFor();
    await keep(page, `portada-390-claro-${locale}`);
    const { userId, cookie } = await account(`idioma-${locale}`);
    await context.addCookies([cookie]);
    await nora(context, userId, BASE, locale);
    await page.goto(`/${locale}/dashboard`);
    await page.getByTestId("agent-canvas").waitFor();
    await keep(page, `guardar-390-claro-${locale}`, { whole: false });
    await page.goto(`/${locale}/dashboard/dia-a-dia`);
    await page.getByTestId("daily-todo").waitFor();
    await keep(page, `dia-a-dia-390-claro-${locale}`);
    await context.close();
  });
}
