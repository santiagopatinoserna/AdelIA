import { type BrowserContext, type Page, expect, test } from "@playwright/test";

import { saveGuest } from "./guests";
import {
  armModelGuard,
  eraseGuest,
  eraseLeftGuests,
  keepGuestSession,
  type ModelGuard,
  note,
  pageErrors,
  sessionUserId,
  shot,
} from "./browser";

// Check 4: erasing her space from Settings finishes and takes her back to
// the landing. A guest of its own, opened the same way as check 2's (the
// landing's record button, which asks no model), so it runs whatever 2 and 3
// did: on 2026-12-26 check 2 failed, the serial chain skipped this one and
// the Settings path went unchecked. 02's afterAll has erased 02's guest
// before this file starts (one worker): never two guests at once. afterAll
// here erases this one if Settings did not, and the teardown if afterAll
// never ran.
//
// Everything by role and accessible name, as she finds it: the gear of the
// top bar, the box, the field that asks for Lucía's name, the button.

const RUN_DIR = process.env.PROD_SMOKE_RUN_DIR!;

let context: BrowserContext;
let page: Page;
let guard: ModelGuard;
let errors: string[];
const guest: { id: string | null; erased: boolean } = { id: null, erased: false };

test.beforeAll(async ({ browser }, testInfo) => {
  const use = testInfo.project.use;
  // What an earlier check left open (its worker died before afterAll) goes
  // before this one opens hers.
  await eraseLeftGuests({ baseURL: use.baseURL!, runDir: RUN_DIR, browser, by: "before check 4" });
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

test("4 Borrar su espacio desde Ajustes: termina y vuelve a la portada", async () => {
  await page.goto("/es");
  await page.getByTestId("landing-record").click();
  await expect(page).toHaveURL(/\/es\/dashboard\/consulta\/grabar/, { timeout: 30_000 });
  guest.id = await sessionUserId(page);
  expect(guest.id, "a guest session after the record button").toBeTruthy();
  saveGuest(RUN_DIR, { id: guest.id!, erased: false, detail: "created by check 4" });
  await keepGuestSession(context, RUN_DIR, guest.id!);

  // From her panel to Settings the way she would go: the gear of the top bar.
  await page.goto("/es/dashboard");
  await page.getByRole("banner").getByRole("link", { name: "Ajustes de cuenta" }).click();
  await expect(page).toHaveURL(/\/es\/dashboard\/settings/);

  const erase = page.getByRole("button", { name: "Eliminar mi cuenta definitivamente" });
  await expect(erase, "disarmed until she confirms twice").toBeDisabled();
  await page.getByRole("checkbox", { name: /Entiendo que esto borra todo para siempre/ }).check();
  await page.getByRole("textbox", { name: "Escribe Lucía para confirmar" }).fill("Lucía");
  await expect(erase).toBeEnabled();
  await shot(page, RUN_DIR, "04-settings-armed");

  const deleted = page.waitForResponse(
    (r) => r.url().endsWith("/api/backend/users/me") && r.request().method() === "DELETE",
  );
  const t0 = Date.now();
  await erase.click();
  const res = await deleted;
  expect(res.status(), "DELETE /users/me").toBe(204);
  guest.erased = true;
  saveGuest(RUN_DIR, { id: guest.id!, erased: true, detail: "erased in Settings by check 4" });

  // It finishes: signed out and on the landing in her language, the record
  // button there again.
  await expect(page).toHaveURL(/\/es\/?$/, { timeout: 30_000 });
  await expect(page.getByTestId("landing-record")).toBeVisible();
  const ms = Date.now() - t0;
  expect(await sessionUserId(page), "session after erasure").toBeNull();
  await page.goto("/es/dashboard");
  await expect(page).toHaveURL(/\/es\/signin/);
  await shot(page, RUN_DIR, "04-after-erase");

  expect(guard.violations, "requests the model guard stopped").toEqual([]);
  expect(errors, "uncaught page errors").toEqual([]);
  note(`guest ${guest.id!.slice(0, 8)} erased in Settings; landing in ${(ms / 1000).toFixed(1)} s; /dashboard now goes to sign-in`);
});
