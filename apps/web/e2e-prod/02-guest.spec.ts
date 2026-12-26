import { type BrowserContext, type Page, expect, test } from "@playwright/test";

import { saveGuest } from "./guests";
import { foreignAges, monthsInGrowthMark, URGENT_QUESTIONS } from "./kit";
import {
  armModelGuard,
  eraseGuest,
  keepGuestSession,
  type ModelGuard,
  note,
  pageErrors,
  sessionUserId,
  shot,
} from "./browser";

// Checks 2 and 3, on ONE guest space, in order: the landing's record button
// opens her space with Lucía (2), and a conversation the model never answers
// because both questions are red flags (3). afterAll always erases her, with
// the guarded DELETE, whatever failed; the teardown does if afterAll never
// ran. Erasing from Settings is check 4, with a guest of its own
// (04-erase.spec.ts): in this serial chain a failure of 2 skipped it, and on
// 2026-12-26 the Settings path went unchecked.

const RUN_DIR = process.env.PROD_SMOKE_RUN_DIR!;
const [FIRST, SECOND] = URGENT_QUESTIONS;

test.describe.configure({ mode: "serial" });

let context: BrowserContext;
let page: Page;
let guard: ModelGuard;
let errors: string[];
const guest: { id: string | null; erased: boolean } = { id: null, erased: false };

test.beforeAll(async ({ browser }, testInfo) => {
  const use = testInfo.project.use;
  context = await browser.newContext({
    baseURL: use.baseURL,
    viewport: use.viewport,
    locale: use.locale,
    serviceWorkers: use.serviceWorkers,
    extraHTTPHeaders: use.extraHTTPHeaders,
  });
  guard = await armModelGuard(context);
  page = await context.newPage();
  errors = pageErrors(page);
});

test.afterAll(async () => {
  try {
    // Also a guest whose id was never read: the session cookie is the proof.
    const id = guest.id ?? (await sessionUserId(page).catch(() => null));
    if (id && !guest.erased) {
      const outcome = await eraseGuest(page, id).catch((e: Error) => ({
        erased: false,
        detail: `cleanup failed: ${e.message}`,
      }));
      saveGuest(RUN_DIR, { id, ...outcome });
    }
  } finally {
    await context.close();
  }
});

test("2 Invitada: grabar abre su espacio con Lucía", async () => {
  await page.goto("/es");
  await page.getByTestId("landing-record").click();
  await expect(page).toHaveURL(/\/es\/dashboard\/consulta\/grabar/, { timeout: 30_000 });

  guest.id = await sessionUserId(page);
  expect(guest.id, "a guest session after the record button").toBeTruthy();
  saveGuest(RUN_DIR, { id: guest.id!, erased: false, detail: "created by check 2" });
  await keepGuestSession(context, RUN_DIR, guest.id!);

  // The consent step: "Grabar" waits for the box. Never pressed here, that
  // would send audio to speech-to-text.
  await expect(page.getByRole("button", { name: "Grabar", exact: true })).toBeDisabled();
  await expect(page.getByRole("checkbox")).toBeVisible();
  await shot(page, RUN_DIR, "02-recorder-consent");

  await page.goto("/es/dashboard");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Lucía");
  await expect(page.getByTestId("today-line")).toContainText("Hoy con Lucía");

  // "Grabar la consulta" on the first screen, without scrolling.
  const record = page.getByTestId("record-consult");
  await expect(record).toBeVisible();
  await expect(record).toHaveText("Grabar la consulta");
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
  const box = (await record.boundingBox())!;
  expect(box.y + box.height, "record button inside the first 844px").toBeLessThanOrEqual(844);

  // "Guardar mi cuenta", once, under the folded "Más" (2026-11-09), and no
  // Telegram offer for a guest.
  await page.getByTestId("panel-more").locator(":scope > summary").click();
  await expect(page.getByTestId("save-account")).toHaveText("Guardar mi cuenta");
  await expect(page.getByTestId("save-account")).toHaveCount(1);
  await expect(page.getByText(/Telegram/)).toHaveCount(0);

  await shot(page, RUN_DIR, "02-panel-lucia");

  // The example questions name no age but Lucía's. Since «AdelIA simple»
  // they live on Preguntar, the menu's third tab, and no longer on the panel
  // (docs/specs/ADELIA_SIMPLE.md): three, the age-fitted one is ask-example.
  // Read, never tapped: a tap would send it to the model.
  await page.goto("/es/dashboard/preguntar");
  const mark = await page.getByTestId("growth-mark").innerText();
  const months = monthsInGrowthMark(mark);
  expect(months, `Lucía's age in "${mark}"`).not.toBeNull();
  await expect(page.getByTestId("ask-example")).toBeVisible();
  const examples = (await page.getByTestId("ask-examples").getByRole("button").allInnerTexts()).map((e) => e.trim());
  expect(examples.length, "example questions on Preguntar").toBeGreaterThan(0);
  for (const example of examples)
    expect(foreignAges(example, months), `example ${example} for ${months} months`).toEqual([]);
  await shot(page, RUN_DIR, "02-preguntar-lucia");

  expect(guard.violations, "requests the model guard stopped").toEqual([]);
  expect(errors, "uncaught page errors").toEqual([]);
  note(`guest ${guest.id!.slice(0, 8)}; Lucía ${months} months; examples on Preguntar ${examples.join(" ")}`);
});

test("3 Conversación sin modelo: dos urgencias y el hilo vuelve", async () => {
  await page.goto("/es/dashboard");
  const field = page.getByTestId("agent-canvas").locator("textarea");
  const answers = page.locator('[data-role="assistant"]');
  const thread = page.getByTestId("agent-message");

  await field.fill(FIRST);
  await field.press("Enter");
  await expect(answers.first()).toContainText("112", { timeout: 30_000 });
  await expect(field).toHaveAttribute("placeholder", "Pregunta más sobre esto");

  await field.fill(SECOND);
  await field.press("Enter");
  await expect(answers).toHaveCount(2, { timeout: 30_000 });
  await expect(answers.nth(1)).toContainText("112");
  await expect(thread).toHaveCount(4);

  expect(guard.turns).toHaveLength(2);
  expect(guard.turns[0].history ?? []).toEqual([]);
  const history = guard.turns[1].history as { role: string; content: string }[];
  expect(history[0]).toEqual({ role: "user", content: FIRST });
  expect(history[1].role).toBe("assistant");
  expect(history[1].content).toContain("112");
  expect(typeof guard.turns[1].thread_id).toBe("string");
  await shot(page, RUN_DIR, "03-conversation");

  // After a reload the conversation is one tap away, whole.
  await page.reload();
  const resume = page.getByTestId("continue-conversation");
  await expect(resume).toHaveText("Seguir la conversación");
  await resume.click();
  await expect(thread).toHaveCount(4);
  await expect(thread.filter({ hasText: FIRST })).toHaveCount(1);
  await expect(thread.filter({ hasText: SECOND })).toHaveCount(1);
  await shot(page, RUN_DIR, "03-resumed");

  expect(guard.violations, "requests the model guard stopped").toEqual([]);
  expect(guard.turns, "no turn sent by the reload").toHaveLength(2);
  expect(errors, "uncaught page errors").toEqual([]);
  note(`2 red-flag turns, history carried, thread resumed after reload; ${guard.modelRequests.length} answering-path requests, all allowed`);
});
