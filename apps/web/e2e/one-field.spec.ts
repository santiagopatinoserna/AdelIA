import { expect, test, type Browser, type Page } from "@playwright/test";
import { Pool } from "pg";

import en from "../messages/en.json";
import es from "../messages/es.json";
import fr from "../messages/fr.json";
import { waitHydrated } from "./utils/ask";
import { isoMonthsAgo, seedProfile } from "./utils/seed";
import { seedUserAndSessionCookie } from "./utils/session";

// One field for everything (docs/specs/ADELIA_SIMPLE.md, point 3): she writes,
// dictates or attaches in the panel's field. The microphone records in the
// browser and Voxtral transcribes; the audio is kept nowhere and the text is
// not sent until she sends it. The clip is the upload the app already had,
// filed under the child she has open.
//
// Chrome records from its fake microphone (playwright.config.ts). No test here
// reaches a transcriber: the transcription is answered by the test, or by the
// REAL API with no key, which is what CI and a self-hosted instance have.

const PHONE = { width: 390, height: 844 };
const SAID = "ha tomado 120 ml";
const PDF = Buffer.from("%PDF-1.4\n% informe de alta\n");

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
  if (seeded.length === 0) return;
  const pool = pgPool();
  try {
    await pool.query("DELETE FROM documents WHERE user_id = ANY($1::uuid[])", [seeded]);
    await pool.query("DELETE FROM users WHERE id = ANY($1::uuid[])", [seeded]);
  } finally {
    await pool.end();
  }
});

async function panel(browser: Browser, tag: string, locale = "es", viewport = PHONE) {
  const { cookie, userId } = await seedUserAndSessionCookie(
    `e2e-field-${tag}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
  );
  seeded.push(userId);
  const profileId = await seedProfile(userId, { displayName: "Lucía", dateOfBirth: isoMonthsAgo(5) });
  const context = await browser.newContext({
    viewport, isMobile: true, hasTouch: true, reducedMotion: "reduce",
  });
  await context.addCookies([cookie]);
  const page = await context.newPage();
  await page.goto(`/${locale}/dashboard`);
  const field = page.getByTestId("agent-canvas").locator("textarea");
  await waitHydrated(field);
  return { context, page, field, userId, profileId };
}

// What left the browser, by path: the proof that a dictation is one request
// and sends nothing else on its own.
function requestsTo(page: Page, path: string) {
  const seen: { type: string | undefined; bytes: number }[] = [];
  page.on("request", (req) => {
    if (req.method() === "POST" && new URL(req.url()).pathname.endsWith(path)) {
      seen.push({
        type: req.headers()["content-type"],
        bytes: req.postDataBuffer()?.length ?? 0,
      });
    }
  });
  return seen;
}

test("es: she dictates, the text lands in the field, and it is sent only when she sends it", async ({
  browser,
}) => {
  const { context, page, field } = await panel(browser, "dictate");
  const dictations = requestsTo(page, "/agent/dictation");
  const turns = requestsTo(page, "/agent/turn");
  const uploads = requestsTo(page, "/documents");
  await page.route("**/api/backend/agent/dictation", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ text: SAID }) }),
  );

  // Empty field: clip, field, microphone. The send button comes with the text.
  const mic = page.getByRole("button", { name: es.agent.listen, exact: true });
  await expect(mic).toBeVisible();
  await expect(page.getByRole("button", { name: es.agent.attach, exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: es.agent.send, exact: true })).toHaveCount(0);

  await mic.click();
  // Said at the moment it matters: her voice is not kept.
  await expect(page.getByTestId("field-note")).toHaveText(es.agent.listening);
  const stop = page.getByRole("button", { name: es.agent.listenStop, exact: true });
  await expect(stop).toHaveAttribute("aria-pressed", "true");
  await page.waitForTimeout(700);
  await stop.click();

  await expect(field).toHaveValue(SAID);
  await expect(page.getByTestId("field-note")).toHaveCount(0);
  // One request, the audio itself as the body, and nothing filed anywhere.
  expect(dictations).toHaveLength(1);
  expect(dictations[0].type).toMatch(/^audio\//);
  expect(dictations[0].bytes).toBeGreaterThan(0);
  expect(uploads).toEqual([]);
  // Not sent: she reads what was understood first.
  expect(turns).toEqual([]);
  await expect(page.getByTestId("confirm-card")).toHaveCount(0);

  // She sends it, and the real API (rules, no model) proposes the note.
  await page.getByRole("button", { name: es.agent.send, exact: true }).click();
  await expect(page.locator('[data-testid="confirm-card"]:visible').getByTestId("confirm-body"))
    .toContainText("120 ml");
  expect(turns).toHaveLength(1);
  // The field is empty again, so the microphone is back.
  await expect(page.getByRole("button", { name: es.agent.listen, exact: true })).toBeVisible();
  await context.close();
});

test("es: with no transcriber the real API says so, in one line, and she can type", async ({
  browser,
}) => {
  // Nothing mocked: the browser's audio goes through the same-origin proxy to
  // the API, which has no key here and answers 503 before reading it.
  const { context, page, field } = await panel(browser, "no-key");
  const answered = page.waitForResponse((r) => r.url().endsWith("/api/backend/agent/dictation"));

  await page.getByRole("button", { name: es.agent.listen, exact: true }).click();
  await page.waitForTimeout(400);
  await page.getByRole("button", { name: es.agent.listenStop, exact: true }).click();

  expect((await answered).status()).toBe(503);
  const note = page.getByTestId("field-note");
  await expect(note).toHaveText(es.agent.dictationUnavailable);
  await expect(note).toHaveAttribute("role", "alert");
  await expect(field).toHaveValue("");
  await field.fill("37,8 de fiebre");
  await expect(page.getByRole("button", { name: es.agent.send, exact: true })).toBeEnabled();
  await context.close();
});

test("es: with today's dictation spent she is told to type, not that it failed", async ({
  browser,
}) => {
  // The API's daily ceiling of seconds (routers/agent.DICTATION_DAY_SECONDS).
  const { context, page, field } = await panel(browser, "day-spent");
  await page.route("**/api/backend/agent/dictation", (route) =>
    route.fulfill({ status: 429, contentType: "application/json", body: "{}" }),
  );
  await page.getByRole("button", { name: es.agent.listen, exact: true }).click();
  await page.waitForTimeout(400);
  await page.getByRole("button", { name: es.agent.listenStop, exact: true }).click();
  await expect(page.getByTestId("field-note")).toHaveText(es.agent.dictationUnavailable);
  await expect(field).toBeEditable();
  await context.close();
});

test("es: a microphone she did not allow, or a silence, is one line and no request", async ({
  browser,
}) => {
  const { context, page, field } = await panel(browser, "denied");
  const dictations = requestsTo(page, "/agent/dictation");
  await page.evaluate(() => {
    navigator.mediaDevices.getUserMedia = () =>
      Promise.reject(new DOMException("denied", "NotAllowedError"));
  });

  await page.getByRole("button", { name: es.agent.listen, exact: true }).click();
  await expect(page.getByTestId("field-note")).toHaveText(es.agent.dictationDenied);
  expect(dictations).toEqual([]);
  // The microphone is offered again, and the field still takes text.
  await expect(page.getByRole("button", { name: es.agent.listen, exact: true })).toBeEnabled();
  await expect(field).toBeEditable();

  // Heard, and nothing in it: the transcriber's empty text is said as such.
  await context.close();
  const quiet = await panel(browser, "silence");
  await quiet.page.route("**/api/backend/agent/dictation", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ text: "" }) }),
  );
  await quiet.page.getByRole("button", { name: es.agent.listen, exact: true }).click();
  await quiet.page.waitForTimeout(400);
  await quiet.page.getByRole("button", { name: es.agent.listenStop, exact: true }).click();
  await expect(quiet.page.getByTestId("field-note")).toHaveText(es.agent.dictationEmpty);
  await expect(quiet.field).toHaveValue("");
  await quiet.context.close();
});

// Modo Consulta kept the browser's recognition one day more than the panel:
// her voice went to whoever makes the browser (review of 2026-12-15). There is
// one microphone now, and the browser's is never asked for.
for (const [locale, catalog] of [["es", es], ["fr", fr]] as const) {
  test(`${locale}: Modo Consulta dictates through the same microphone as the panel`, async ({
    browser,
  }) => {
    const { context, page } = await panel(browser, `consulta-${locale}`, locale);
    await page.addInitScript(() => {
      const asked = () => {
        (window as unknown as { browserHeard: boolean }).browserHeard = true;
        throw new Error("the browser's recognition was used");
      };
      Object.assign(window, { SpeechRecognition: asked, webkitSpeechRecognition: asked });
    });
    const dictations = requestsTo(page, "/agent/dictation");
    const chats = requestsTo(page, "/chat");
    await page.route("**/api/backend/agent/dictation", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ text: SAID }) }),
    );
    await page.goto(`/${locale}/dashboard/consulta`);
    const field = page.getByLabel(catalog.consulta.emptyPrompt);
    await waitHydrated(field);
    await field.fill("Dice que");

    await page.getByRole("button", { name: catalog.agent.listen, exact: true }).click();
    await expect(page.getByTestId("field-note")).toHaveText(catalog.agent.listening);
    // Nothing is asked while she is still talking.
    const ask = page.getByRole("button", { name: catalog.consulta.generate, exact: true });
    await expect(ask).toBeDisabled();
    await page.waitForTimeout(500);
    await page.getByRole("button", { name: catalog.agent.listenStop, exact: true }).click();

    // After what she had typed, and not sent: she reads it first.
    await expect(field).toHaveValue(`Dice que ${SAID}`);
    await expect(page.getByTestId("field-note")).toHaveCount(0);
    await expect(ask).toBeEnabled();
    expect(dictations).toHaveLength(1);
    expect(dictations[0].type).toMatch(/^audio\//);
    expect(chats).toEqual([]);
    expect(await page.evaluate(() => "browserHeard" in window)).toBe(false);
    await context.close();
  });
}

test("es: the clip files a document under the child she has open", async ({ browser }) => {
  const { context, page, userId, profileId } = await panel(browser, "clip");
  const input = page.getByTestId("attach-input");
  const uploaded = page.waitForResponse(
    (r) => r.url().endsWith("/api/backend/documents") && r.request().method() === "POST",
  );

  await input.setInputFiles({ name: "informe-alta.pdf", mimeType: "application/pdf", buffer: PDF });

  const res = await uploaded;
  expect(res.status()).toBe(201);
  const { id } = (await res.json()) as { id: string };
  const note = page.getByTestId("field-note");
  await expect(note).toContainText(es.agent.attachDone.replace("{name}", "informe-alta.pdf"));
  await expect(note).toHaveAttribute("role", "status");
  await expect(note.getByRole("link", { name: es.agent.attachSee })).toHaveAttribute(
    "href", `/es/dashboard/documents/${id}`,
  );

  const pool = pgPool();
  try {
    const { rows } = await pool.query(
      "SELECT profile_id, source, mime_type FROM documents WHERE user_id = $1",
      [userId],
    );
    expect(rows).toEqual([{ profile_id: profileId, source: "web", mime_type: "application/pdf" }]);
  } finally {
    await pool.end();
  }
  await context.close();
});

test("es: a file the vault does not take is refused before it leaves the phone", async ({
  browser,
}) => {
  const { context, page } = await panel(browser, "clip-type");
  const uploads = requestsTo(page, "/documents");

  await page.getByTestId("attach-input").setInputFiles({
    name: "notas.txt", mimeType: "text/plain", buffer: Buffer.from("hola"),
  });

  const note = page.getByTestId("field-note");
  await expect(note).toHaveText(es.upload.errType);
  await expect(note).toHaveAttribute("role", "alert");
  expect(uploads).toEqual([]);
  await context.close();
});

for (const [locale, catalog] of [["es", es], ["en", en], ["fr", fr]] as const) {
  test(`${locale}: at 360 px the field is three controls of 44 px and nothing scrolls sideways`, async ({
    browser,
  }) => {
    const { context, page } = await panel(browser, `row-${locale}`, locale, { width: 360, height: 780 });
    const row = page.locator("[data-early-scope]");
    const boxes = await row.locator("button:visible, textarea:visible").evaluateAll((els) =>
      els.map((el) => {
        const r = el.getBoundingClientRect();
        return {
          name: el.getAttribute("aria-label"), tag: el.tagName,
          width: Math.round(r.width), height: Math.round(r.height), right: Math.round(r.right),
        };
      }),
    );
    expect(boxes.map((b) => b.name)).toEqual([
      catalog.agent.attach, catalog.agent.inputLabel, catalog.agent.listen,
    ]);
    for (const b of boxes.filter((box) => box.tag === "BUTTON")) {
      expect(b.width, b.name ?? "").toBeGreaterThanOrEqual(44);
      expect(b.height, b.name ?? "").toBeGreaterThanOrEqual(44);
    }
    expect(Math.max(...boxes.map((b) => b.right))).toBeLessThanOrEqual(360);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    await context.close();
  });
}
