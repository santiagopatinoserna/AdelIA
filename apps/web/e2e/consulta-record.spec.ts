import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { Pool } from "pg";

import { isoMonthsAgo, seedProfile } from "./utils/seed";
import { seedUserAndSessionCookie } from "./utils/session";

test.describe("consulta recorder", () => {
  test.beforeEach(async ({ page, context }) => {
    const { cookie } = await seedUserAndSessionCookie(
      `e2e-consulta-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
    );
    await context.addCookies([cookie]);
    await page.goto("/es/dashboard/consulta/grabar");
  });

  test("gate blocks recording until informed checkbox", async ({ page }) => {
    const start = page.getByRole("button", { name: "Grabar" });
    await expect(start).toBeDisabled();
    await page.getByRole("checkbox").check();
    await expect(start).toBeEnabled();
  });

  // QA 2026-11-12, 10/10: the "Grabar consulta" shortcut opens this page with
  // a full load, and a tick made before React hydrated left the box ticked
  // and "Grabar" disabled under it. The scripts are held until she has
  // ticked, so the tick is the native one React never saw.
  test("a tick made before the page is ready still enables 'Grabar'", async ({ page }) => {
    let release!: () => void;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route("**/_next/static/**/*.js", async (route) => {
      await held;
      await route.continue();
    });
    await page.goto("/es/dashboard/consulta/grabar", { waitUntil: "domcontentloaded" });
    const box = page.getByRole("checkbox");
    const start = page.getByRole("button", { name: "Grabar" });
    await box.check();
    await expect(start).toBeDisabled(); // nothing has hydrated yet
    release();
    await expect(start).toBeEnabled({ timeout: 60_000 });
    await expect(box).toBeChecked();
  });

  // Only a refusal is a permission problem. A busy or missing mic used to
  // say "no tiene permiso" and sent her to a setting that was already right.
  for (const [errorName, line] of [
    ["NotReadableError", "El micrófono está ocupado o no aparece"],
    ["NotFoundError", "El micrófono está ocupado o no aparece"],
    ["AbortError", "El micrófono está ocupado o no aparece"],
    ["NotAllowedError", "AdelIA no tiene permiso de micrófono"],
  ] as const) {
    test(`getUserMedia ${errorName} gets its own line`, async ({ page }) => {
      await page.addInitScript((name) => {
        navigator.mediaDevices.getUserMedia = () =>
          Promise.reject(new DOMException("stub", name));
      }, errorName);
      await page.reload();
      await page.getByRole("checkbox").check();
      await page.getByRole("button", { name: "Grabar" }).click();
      const alert = page.getByRole("alert").filter({ hasText: line });
      await expect(alert).toBeVisible();
      if (errorName !== "NotAllowedError") {
        await expect(alert).toContainText("vuelve a tocar Grabar");
        await expect(page.getByText("no tiene permiso", { exact: false })).toHaveCount(0);
      }
      // Still at the gate: she can tap again once the call is over.
      await expect(page.getByRole("button", { name: "Grabar" })).toBeEnabled();
    });
  }

  // An in-app browser (WhatsApp, Instagram) has no recording API at all. The
  // busy-mic line sent her to close apps that were not the problem.
  test("a browser that cannot record says so and names the way out", async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(Navigator.prototype, "mediaDevices", {
        get: () => undefined,
        configurable: true,
      });
    });
    await page.reload();
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Grabar" }).click();
    const alert = page.getByRole("alert").filter({ hasText: "Este navegador no deja grabar" });
    await expect(alert).toHaveText(
      "Este navegador no deja grabar. Abre esta página en Chrome o Safari.",
    );
    await expect(page.getByText("ocupado", { exact: false })).toHaveCount(0);
  });

  // Two taps: the first only arms the link (label changes, nothing is
  // discarded), the second discards and logs the declined event.
  test("kill switch discards audio and logs declined event", async ({ page }) => {
    let uploaded = false;
    let declined = false;
    await page.route("**/api/backend/documents", (route) => {
      uploaded = true;
      return route.fulfill({ status: 500 });
    });
    await page.route("**/api/backend/consent-events", (route) => {
      declined = true;
      return route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ id: "x", created_at: "now" }),
      });
    });
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Grabar" }).click();
    await expect(page.getByRole("status")).toContainText("Grabando");
    await page.getByRole("button", { name: "El profesional se opone" }).click();
    const confirm = page.getByRole("button", { name: "Toca otra vez para descartar la grabación" });
    await expect(confirm).toBeVisible();
    await expect(page.getByRole("status")).toContainText("Grabando");
    expect(declined).toBe(false);
    await confirm.click();
    await expect(page.getByText("Grabación descartada", { exact: false })).toBeVisible();
    await expect.poll(() => declined).toBe(true);
    expect(uploaded).toBe(false);
  });

  test("kill switch: one tap left alone disarms itself and keeps recording", async ({ page }) => {
    let declined = false;
    await page.route("**/api/backend/consent-events", (route) => {
      declined = true;
      return route.fulfill({ status: 201, contentType: "application/json", body: "{}" });
    });
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Grabar" }).click();
    await expect(page.getByRole("status")).toContainText("Grabando");
    const stop = page.getByRole("button", { name: "Terminar y guardar" });
    const decline = page.getByRole("button", { name: "El profesional se opone" });
    // Not next to Stop any more: at least 24px below it.
    const stopBox = await stop.boundingBox();
    const declineBox = await decline.boundingBox();
    expect(declineBox!.y - (stopBox!.y + stopBox!.height)).toBeGreaterThanOrEqual(24);
    expect(declineBox!.height).toBeGreaterThanOrEqual(44);
    await decline.click();
    await expect(page.getByRole("button", { name: "Toca otra vez para descartar la grabación" })).toBeVisible();
    await page.waitForTimeout(4500);
    await expect(decline).toBeVisible();
    await expect(page.getByRole("status")).toContainText("Grabando");
    expect(declined).toBe(false);
  });

  // NOTE: depends on Chromium's fake audio device actually feeding
  // MediaRecorder.ondataavailable in headless mode. If this flakes in CI,
  // per the Task 10 controller ruling this is the one test allowed to become
  // test.fixme() with a comment — gate + kill-switch + professionals are the
  // hard requirement, not this one.
  test("record → stop uploads source=consulta with consent version", async ({ page }) => {
    const form: Record<string, string> = {};
    await page.route("**/api/backend/documents", async (route) => {
      const req = route.request();
      const body = req.postDataBuffer()?.toString("latin1") ?? "";
      for (const field of ["source", "consent_policy_version", "locale", "interrupted"]) {
        const m = body.match(new RegExp(`name="${field}"\\r\\n\\r\\n([^\\r]+)`));
        if (m) form[field] = m[1];
      }
      return route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ id: "00000000-0000-0000-0000-000000000001", status: "processing" }),
      });
    });
    await page.route("**/api/backend/documents/*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id: "00000000-0000-0000-0000-000000000001", status: "ready" }),
      }),
    );
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Grabar" }).click();
    await page.waitForTimeout(1500); // capture some fake-device audio
    await page.getByRole("button", { name: "Terminar y guardar" }).click();
    await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({ timeout: 15_000 });
    expect(form.source).toBe("consulta");
    expect(form.consent_policy_version).toBe("2026-08-17");
    // A visit she stopped herself is whole: no "interrupted" flag.
    expect(form.interrupted).toBeUndefined();
  });

  // Third QA wave 2026-11-13 (review of the summary package): a call that
  // takes the mic, a track that ends or an iOS interruption stops the
  // recorder without her tap. That recording ends wherever it was cut, so it
  // goes up flagged like a reload's and its last sentence is not summarised.
  test("a recording the browser stops by itself is uploaded as cut", async ({ page }) => {
    const form: Record<string, string> = {};
    await page.route("**/api/backend/documents", async (route) => {
      const body = route.request().postDataBuffer()?.toString("latin1") ?? "";
      for (const field of ["source", "interrupted"]) {
        const m = body.match(new RegExp(`name="${field}"\\r\\n\\r\\n([^\\r]+)`));
        if (m) form[field] = m[1];
      }
      return route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ id: "00000000-0000-0000-0000-000000000004", status: "processing" }),
      });
    });
    await page.route("**/api/backend/documents/*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id: "00000000-0000-0000-0000-000000000004", status: "ready" }),
      }),
    );
    // A handle on the recorder the page creates, to stop it as the browser would.
    await page.evaluate(() => {
      const real = MediaRecorder.prototype.start;
      MediaRecorder.prototype.start = function (this: MediaRecorder, timeslice?: number) {
        (window as unknown as { __rec?: MediaRecorder }).__rec = this;
        return real.call(this, timeslice);
      };
    });
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Grabar" }).click();
    await expect(page.getByRole("status")).toContainText("Grabando");
    await page.waitForTimeout(1500); // capture some fake-device audio
    const stopped = await page.evaluate(() => {
      const rec = (window as unknown as { __rec?: MediaRecorder }).__rec;
      rec?.stop();
      return Boolean(rec);
    });
    expect(stopped).toBe(true);
    await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({ timeout: 15_000 });
    expect(form.source).toBe("consulta");
    expect(form.interrupted).toBe("true");
  });

  // QA 2026-11-12: after the visit nothing led back to the conversation. The
  // first, primary button now asks about it there (/dashboard?ask=, contract
  // C2), then the transcript, then the summary for the pediatrician.
  // Phone shell: the bottom tab bar only exists below md.
  test.describe("navigation lock (390x844)", () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test("a tab tap while recording asks first; 'Seguir grabando' keeps the mic open, 'Terminar y guardar' uploads", async ({ page }) => {
      let uploads = 0;
      await page.route("**/api/backend/documents", (route) => {
        uploads += 1;
        return route.fulfill({
          status: 201,
          contentType: "application/json",
          body: JSON.stringify({ id: "00000000-0000-0000-0000-000000000002", status: "processing" }),
        });
      });
      await page.route("**/api/backend/documents/*", (route) =>
        route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ id: "00000000-0000-0000-0000-000000000002", status: "ready" }),
        }),
      );
      const recorderUrl = /\/es\/dashboard\/consulta\/grabar$/;
      const tabBar = page.getByRole("navigation", { name: "Secciones" });
      const historyTab = tabBar.getByRole("link", { name: "Historial" });
      const dialog = page.getByRole("dialog");

      await page.getByRole("checkbox").check();
      await page.getByRole("button", { name: "Grabar" }).click();
      await expect(page.getByRole("status")).toContainText("Grabando");
      // The shell is marked as locked (tab bar and header dimmed, beforeunload armed).
      await expect(page.locator("html")).toHaveAttribute("data-recording", "");
      await expect(tabBar).toHaveAttribute("data-locked", "");

      // Tab bar: the URL does not change, the question comes up instead.
      await historyTab.click();
      await expect(dialog).toBeVisible();
      await expect(dialog.getByRole("heading", { name: "¿Terminar la grabación?" })).toBeVisible();
      await expect(page).toHaveURL(recorderUrl);
      expect(uploads).toBe(0);

      await dialog.getByRole("button", { name: "Seguir grabando" }).click();
      await expect(dialog).toBeHidden();
      await expect(page.getByRole("status")).toContainText("Grabando");
      await expect(page).toHaveURL(recorderUrl);

      // Header link (the settings gear) and Escape: same guard, same outcome.
      await page.getByRole("link", { name: "Ajustes de cuenta" }).click();
      await expect(dialog).toBeVisible();
      await expect(page).toHaveURL(recorderUrl);
      await page.keyboard.press("Escape");
      await expect(dialog).toBeHidden();
      await expect(page.getByRole("status")).toContainText("Grabando");

      // Browser Back: intercepted too, still on the recorder.
      await page.evaluate(() => window.history.back());
      await expect(dialog).toBeVisible();
      await expect(page).toHaveURL(recorderUrl);
      await dialog.getByRole("button", { name: "Seguir grabando" }).click();
      await expect(dialog).toBeHidden();

      // "Terminar y guardar" from the dialog = the Stop button: the audio is uploaded, not discarded.
      await historyTab.click();
      await dialog.getByRole("button", { name: "Terminar y guardar" }).click();
      await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({ timeout: 15_000 });
      expect(uploads).toBe(1);
      await expect(page.locator("html")).not.toHaveAttribute("data-recording", "");

      // Saved: the tab bar navigates again.
      await historyTab.click();
      await expect(page).toHaveURL(/\/es\/dashboard\/overview$/);
    });

    // After a failed upload the audio exists only in memory: the lock stays,
    // a tab tap asks, "Reintentar" re-posts the same bytes, and "Descartar"
    // from the dialog is the deliberate way out.
    test("a failed upload keeps the lock: a tab tap asks, 'Reintentar' re-posts, 'Descartar' lifts it", async ({ page }) => {
      let uploads = 0;
      await page.route("**/api/backend/documents", (route) => {
        uploads += 1;
        return route.fulfill({ status: 500 });
      });
      const recorderUrl = /\/es\/dashboard\/consulta\/grabar$/;
      const historyTab = page.getByRole("navigation", { name: "Secciones" }).getByRole("link", { name: "Historial" });
      const dialog = page.getByRole("dialog");
      const failure = page.getByRole("alert").filter({ hasText: "No se pudo subir la grabación" });

      await page.getByRole("checkbox").check();
      await page.getByRole("button", { name: "Grabar" }).click();
      await expect(page.getByRole("status")).toContainText("Grabando");
      await page.waitForTimeout(1500);
      await page.getByRole("button", { name: "Terminar y guardar" }).click();
      await expect(failure).toBeVisible({ timeout: 15_000 });
      expect(uploads).toBe(1);
      await expect(page.locator("html")).toHaveAttribute("data-recording", "");

      await historyTab.click();
      await expect(dialog).toBeVisible();
      await expect(dialog.getByRole("heading", { name: "¿Salir sin guardar la consulta?" })).toBeVisible();
      await expect(page).toHaveURL(recorderUrl);

      await dialog.getByRole("button", { name: "Reintentar" }).click();
      await expect(dialog).toBeHidden();
      await expect.poll(() => uploads).toBe(2);
      await expect(failure).toBeVisible();
      await expect(page).toHaveURL(recorderUrl);
      await expect(page.locator("html")).toHaveAttribute("data-recording", "");

      await historyTab.click();
      await dialog.getByRole("button", { name: "Descartar la grabación" }).click();
      await expect(dialog).toBeHidden();
      await expect(page.getByRole("button", { name: "Grabar" })).toBeVisible();
      await expect(page.locator("html")).not.toHaveAttribute("data-recording", "");
      await historyTab.click();
      await expect(page).toHaveURL(/\/es\/dashboard\/overview$/);
    });
  });
});

// The recording is also kept on the device (lib/consulta-draft): a reload, a
// closed tab or a killed one lost the whole visit (QA 2026-11-12, 6/6).
test.describe("interrupted recording", () => {
  test.describe.configure({ timeout: 180_000 });

  async function draftCount(page: Page): Promise<number> {
    return page.evaluate(
      () =>
        new Promise<number>((resolve, reject) => {
          const req = indexedDB.open("adelia-consulta", 1);
          req.onupgradeneeded = () => req.result.createObjectStore("draft");
          req.onerror = () => reject(req.error);
          req.onsuccess = () => {
            const db = req.result;
            const count = db.transaction("draft").objectStore("draft").count();
            count.onsuccess = () => {
              db.close();
              resolve(count.result);
            };
          };
        }),
    );
  }

  // A draft as the recorder leaves it after a killed tab, written straight
  // into the device store: the tests below are about what the recorder does
  // with it, not about MediaRecorder, so they need no recording.
  // `accountId` and `complete` are what the recorder writes since 2026-12-14,
  // in the slot of that account since 2026-12-15 (its keys start with the
  // account); a draft seeded without them is one an older build left on the
  // device, under keys with no account.
  async function seedDraft(
    page: Page,
    meta: {
      profileId: string | null;
      startedAt: number;
      policyVersion?: string;
      accountId?: string;
      complete?: boolean;
    },
  ) {
    await page.evaluate(
      (m) =>
        new Promise<void>((resolve, reject) => {
          const req = indexedDB.open("adelia-consulta", 1);
          req.onupgradeneeded = () => req.result.createObjectStore("draft");
          req.onerror = () => reject(req.error);
          req.onsuccess = () => {
            const db = req.result;
            const tx = db.transaction("draft", "readwrite");
            const store = tx.objectStore("draft");
            const slot = m.accountId ? `${m.accountId}/` : "";
            store.put({ mime: "audio/webm", ...m }, `${slot}meta`);
            for (const [i, fill] of [7, 8].entries()) {
              const bytes = new Uint8Array(4096).fill(fill).buffer;
              store.put({ type: "audio/webm", bytes }, `${slot}chunk-00000${i}`);
            }
            tx.oncomplete = () => {
              db.close();
              resolve();
            };
            tx.onerror = () => reject(tx.error);
          };
        }),
      meta,
    );
  }

  async function seedAccount(page: Page, context: BrowserContext, children: string[]) {
    const { cookie, userId } = await seedUserAndSessionCookie(
      `e2e-consulta-draft-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
    );
    // The first child is the default one, the child the page starts on. An
    // account has one default (idx_profiles_one_default_per_user), so the
    // siblings go in here and not through seedProfile.
    const [first, ...siblings] = children;
    const ids = [await seedProfile(userId, { displayName: first, dateOfBirth: isoMonthsAgo(9) })];
    if (siblings.length) {
      const db = new Pool({
        host: process.env.POSTGRES_HOST ?? "localhost",
        port: Number(process.env.POSTGRES_PORT ?? "5434"),
        user: process.env.POSTGRES_USER ?? "adelia",
        password: process.env.POSTGRES_PASSWORD ?? "adelia_dev",
        database: process.env.POSTGRES_DB ?? "adelia",
      });
      for (const name of siblings) {
        const { rows } = await db.query(
          `INSERT INTO profiles (user_id, display_name, relationship, date_of_birth, is_default)
           VALUES ($1, $2, 'child', $3::date, false) RETURNING id`,
          [userId, name, isoMonthsAgo(30)],
        );
        ids.push(rows[0].id as string);
      }
      await db.end();
    }
    await context.addCookies([cookie]);
    await page.goto("/es/dashboard/consulta/grabar");
    await expect(page.getByRole("button", { name: "Grabar", exact: true })).toBeVisible();
    return ids;
  }

  // Holds every indexedDB.open until the test calls window.__releaseDraftCheck
  // (or for good): the device check that runs when the recorder opens.
  function holdDeviceCheck() {
    const realOpen = IDBFactory.prototype.open;
    let release!: () => void;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    (window as unknown as { __releaseDraftCheck: () => void }).__releaseDraftCheck = release;
    IDBFactory.prototype.open = function (this: IDBFactory, name: string, version?: number) {
      const fake = {} as Record<string, unknown>;
      void held.then(() => {
        const real = realOpen.call(this, name, version);
        Object.defineProperty(fake, "result", { get: () => real.result });
        Object.defineProperty(fake, "error", { get: () => real.error });
        for (const ev of ["onupgradeneeded", "onsuccess", "onerror"] as const) {
          real[ev] = (e: Event) => (fake[ev] as ((e: Event) => void) | undefined)?.(e);
        }
      });
      return fake as unknown as IDBOpenDBRequest;
    };
  }

  // After a reload the active child is the default one. A sibling's
  // interrupted visit went up to her own record, but "Preparar resumen" then
  // read the default child's.
  test("a sibling's interrupted visit makes her the active child", async ({ page, context }) => {
    const [, nora] = await seedAccount(page, context, ["Leo", "Nora"]);
    const startedAt = Date.now() - 2 * 24 * 60 * 60 * 1000;
    await seedDraft(page, { profileId: nora, startedAt, policyVersion: "2026-01-01" });
    const form: Record<string, string> = {};
    await page.route("**/api/backend/documents", async (route) => {
      const text = (route.request().postDataBuffer() ?? Buffer.alloc(0)).toString("latin1");
      for (const field of ["profile_id", "consent_policy_version", "recorded_at"]) {
        const m = text.match(new RegExp(`name="${field}"\\r\\n\\r\\n([^\\r]+)`));
        if (m) form[field] = m[1];
      }
      form.filename = text.match(/filename="([^"]+)"/)?.[1] ?? "";
      const id = "00000000-0000-0000-0000-0000000000d2";
      return route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ id, status: "processing" }),
      });
    });
    await page.route("**/api/backend/documents/*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id: "00000000-0000-0000-0000-0000000000d2", status: "ready" }),
      }),
    );
    await page.reload();

    await expect(page.getByText("la consulta de Nora", { exact: false })).toBeVisible();
    await page.getByRole("button", { name: "Subir la grabación interrumpida" }).click();
    await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({
      timeout: 15_000,
    });
    expect(form.profile_id).toBe(nora);
    // The consent she gave when she recorded, and the day she recorded.
    expect(form.consent_policy_version).toBe("2026-01-01");
    expect(form.filename).toBe(`consulta-${new Date(startedAt).toISOString().slice(0, 10)}.webm`);
    // And when it began, by this device's clock: the API files it there.
    expect(form.recorded_at).toBe(new Date(startedAt).toISOString());

    let created: { profile_id?: string } | null = null;
    await page.route("**/api/backend/briefings", (route) => {
      if (route.request().method() !== "POST") return route.continue();
      created = route.request().postDataJSON();
      return route.fulfill({ status: 500 });
    });
    await page.getByRole("link", { name: "Preparar resumen para el pediatra" }).click();
    await page.getByRole("combobox", { name: "¿Qué médico verás?" }).selectOption({ label: "Pediatría" });
    await page.getByRole("button", { name: "Generar briefing" }).click({ timeout: 60_000 });
    await expect.poll(() => created?.profile_id).toBe(nora);
  });

  // "Grabar" waits for the device check. A tap before it started a new
  // draft, whose clear() erased the interrupted visit before it was offered,
  // on exactly the reopen-after-a-killed-tab path.
  test("'Grabar' waits for the device check, so an early start cannot erase a visit", async ({
    page,
    context,
  }) => {
    const [leo] = await seedAccount(page, context, ["Leo"]);
    await seedDraft(page, { profileId: leo, startedAt: Date.now() - 60_000 });
    await page.addInitScript(holdDeviceCheck);
    await page.reload();
    await page.getByRole("checkbox").check();
    // React has read the tick (the hint is gone), and "Grabar" still waits.
    // Generous: on a busy dev server hydration alone can take seconds.
    await expect(page.getByText("Marca la casilla de arriba")).toHaveCount(0, { timeout: 60_000 });
    await expect(page.getByRole("button", { name: "Grabar", exact: true })).toBeDisabled();

    await page.evaluate(() =>
      (window as unknown as { __releaseDraftCheck: () => void }).__releaseDraftCheck(),
    );
    await expect(page.getByText("la consulta de Leo", { exact: false })).toBeVisible();
    await expect.poll(() => draftCount(page)).toBe(3);
  });

  // ...but a device store that never answers (some WebKit builds on a cold
  // start) must not keep the mic shut: the backup is lost, not the visit.
  test("a device store that never answers does not keep 'Grabar' disabled", async ({
    page,
    context,
  }) => {
    await seedAccount(page, context, ["Leo"]);
    await page.addInitScript(holdDeviceCheck);
    await page.reload();
    await page.getByRole("checkbox").check();
    const start = page.getByRole("button", { name: "Grabar", exact: true });
    await expect(start).toBeEnabled({ timeout: 10_000 });
    await start.click();
    await expect(page.getByRole("status")).toContainText("Grabando");
  });

  // "Descartarla" sits right under the primary button and erases a visit
  // that cannot be recorded again: two taps, like the kill switch.
  test("dropping an interrupted visit takes two taps", async ({ page, context }) => {
    const [leo] = await seedAccount(page, context, ["Leo"]);
    await seedDraft(page, { profileId: leo, startedAt: Date.now() - 60_000 });
    await page.reload();

    await page.getByRole("button", { name: "Descartarla" }).click();
    const confirm = page.getByRole("button", { name: "Toca otra vez para borrarla" });
    await expect(confirm).toBeVisible();
    await expect(page.getByText("la consulta de Leo", { exact: false })).toBeVisible();
    expect(await draftCount(page)).toBe(3);

    await confirm.click();
    await expect(page.getByRole("button", { name: "Grabar", exact: true })).toBeVisible();
    await expect.poll(() => draftCount(page)).toBe(0);
  });

  // A draft never offered (another account's child on a shared phone) used
  // to stay on the device for good. After 7 days it is deleted, not offered.
  // Whoever it belongs to: since each account has its own (2026-12-15) the next
  // recording no longer erases another one's, so this is what ends it.
  test("a draft older than 7 days is deleted, not offered", async ({ page, context }) => {
    const [leo] = await seedAccount(page, context, ["Leo"]);
    const long = Date.now() - 8 * 24 * 60 * 60 * 1000;
    await seedDraft(page, { profileId: leo, startedAt: long });
    await seedDraft(page, { accountId: crypto.randomUUID(), profileId: null, startedAt: long });
    await seedDraft(page, { accountId: await accountOf(page), profileId: leo, startedAt: long });
    await page.reload();
    await page.getByRole("checkbox").check();
    await expect(page.getByRole("button", { name: "Grabar", exact: true })).toBeEnabled();
    await expect(page.getByText("se cortó antes de subirse", { exact: false })).toHaveCount(0);
    await expect.poll(() => draftCount(page)).toBe(0);
  });

  // `rows`: how many the store must hold for a chunk of this recording to be in
  // (its meta and one chunk, plus what other accounts left there).
  async function recordPastOneChunk(page: Page, rows = 2) {
    await page.goto("/es/dashboard/consulta/grabar");
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Grabar" }).click();
    await expect(page.getByRole("status")).toContainText("Grabando");
    // MediaRecorder hands over a chunk every second; wait for the first one
    // (meta + at least one chunk on the device).
    await expect.poll(() => draftCount(page), { timeout: 30_000 }).toBeGreaterThanOrEqual(rows);
  }

  test("a reload mid-visit offers to upload it, for her child, and then forgets it", async ({
    page,
    context,
  }) => {
    const { cookie, userId } = await seedUserAndSessionCookie(
      `e2e-consulta-draft-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
    );
    const profileId = await seedProfile(userId, {
      displayName: "Leo",
      dateOfBirth: isoMonthsAgo(9),
    });
    await context.addCookies([cookie]);
    const form: Record<string, string> = {};
    let uploads = 0;
    let bytes = 0;
    await page.route("**/api/backend/documents", async (route) => {
      uploads += 1;
      const body = route.request().postDataBuffer() ?? Buffer.alloc(0);
      bytes = body.length;
      const text = body.toString("latin1");
      for (const field of ["source", "profile_id", "consent_policy_version", "interrupted"]) {
        const m = text.match(new RegExp(`name="${field}"\\r\\n\\r\\n([^\\r]+)`));
        if (m) form[field] = m[1];
      }
      return route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ id: "00000000-0000-0000-0000-0000000000d1", status: "processing" }),
      });
    });
    await page.route("**/api/backend/documents/*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id: "00000000-0000-0000-0000-0000000000d1", status: "ready" }),
      }),
    );

    await recordPastOneChunk(page);
    // The guard arms beforeunload; she confirms the reload, as on a phone.
    page.on("dialog", (dialog) => void dialog.accept());
    await page.reload();
    expect(uploads).toBe(0);

    await expect(page.getByText("se cortó antes de subirse", { exact: false })).toBeVisible();
    // Named, so a mother of two knows whose visit it is.
    await expect(page.getByText("la consulta de Leo", { exact: false })).toBeVisible();
    await expect(page.getByRole("button", { name: "Grabar", exact: true })).toHaveCount(0);
    await page.getByRole("button", { name: "Subir la grabación interrumpida" }).click();
    await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({ timeout: 15_000 });
    expect(uploads).toBe(1);
    expect(bytes).toBeGreaterThan(1_000);
    expect(form.source).toBe("consulta");
    expect(form.profile_id).toBe(profileId);
    expect(form.consent_policy_version).toBe("2026-08-17");
    // Third QA wave 2026-11-13: a cut inside "treinta y ocho" was summarised as
    // "sube de 30" with no mark. The server is told the recording was cut, so
    // the summary leaves out the last sentence and says so.
    expect(form.interrupted).toBe("true");

    // Uploaded: nothing stays on the device and nothing is offered again.
    await expect.poll(() => draftCount(page)).toBe(0);
  });

  // What the recorder wrote about this account's draft on the device
  // (lib/consulta-draft DraftMeta), read straight from the store.
  async function draftMeta(
    page: Page,
    accountId: string,
  ): Promise<Record<string, unknown> | null> {
    return page.evaluate(
      (account) =>
        new Promise<Record<string, unknown> | null>((resolve, reject) => {
          const req = indexedDB.open("adelia-consulta", 1);
          req.onupgradeneeded = () => req.result.createObjectStore("draft");
          req.onerror = () => reject(req.error);
          req.onsuccess = () => {
            const db = req.result;
            const get = db.transaction("draft").objectStore("draft").get(`${account}/meta`);
            get.onsuccess = () => {
              db.close();
              resolve((get.result as Record<string, unknown> | undefined) ?? null);
            };
          };
        }),
      accountId,
    );
  }

  // Every key in the device store: whose visits it holds.
  async function draftKeys(page: Page): Promise<string[]> {
    return page.evaluate(
      () =>
        new Promise<string[]>((resolve, reject) => {
          const req = indexedDB.open("adelia-consulta", 1);
          req.onupgradeneeded = () => req.result.createObjectStore("draft");
          req.onerror = () => reject(req.error);
          req.onsuccess = () => {
            const db = req.result;
            const keys = db.transaction("draft").objectStore("draft").getAllKeys();
            keys.onsuccess = () => {
              db.close();
              resolve(keys.result.map(String));
            };
          };
        }),
    );
  }

  // The fields of each POST /documents the recorder sent, in order. The
  // backend is simulated, as everywhere in this file: `outcomes` is the status
  // it answers to each upload in turn (the last one repeats).
  async function simulateUploads(page: Page, outcomes: number[]) {
    const forms: Record<string, string>[] = [];
    const id = "00000000-0000-0000-0000-0000000000d3";
    await page.route("**/api/backend/documents", async (route) => {
      const text = (route.request().postDataBuffer() ?? Buffer.alloc(0)).toString("latin1");
      const form: Record<string, string> = {};
      for (const field of [
        "source",
        "profile_id",
        "consent_policy_version",
        "interrupted",
        "recorded_at",
      ]) {
        const m = text.match(new RegExp(`name="${field}"\\r\\n\\r\\n([^\\r]+)`));
        if (m) form[field] = m[1];
      }
      forms.push(form);
      const status = outcomes[Math.min(forms.length, outcomes.length) - 1];
      if (status !== 201) return route.fulfill({ status });
      return route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ id, status: "processing" }),
      });
    });
    await page.route("**/api/backend/documents/*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id, status: "ready" }),
      }),
    );
    return forms;
  }

  // Web review 2026-12-14: every recovered draft went up as "interrupted",
  // also the visit she had stopped herself and whose upload failed (no
  // coverage in the consulting room, then the tab dies). The server then left
  // its last sentence, usually the doctor's closing instruction, out of the
  // summary and marked the transcript as cut. Her own stop is now written on
  // the draft, and a whole visit goes up as whole.
  test("a visit she finished, whose upload failed, is recovered whole and not as cut", async ({
    page,
    context,
  }) => {
    const { cookie, userId } = await seedUserAndSessionCookie(
      `e2e-consulta-draft-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
    );
    const profileId = await seedProfile(userId, {
      displayName: "Leo",
      dateOfBirth: isoMonthsAgo(9),
    });
    await context.addCookies([cookie]);
    // Simulated backend: the first upload fails, the one after the reload lands.
    const forms = await simulateUploads(page, [503, 201]);

    await recordPastOneChunk(page);
    await page.getByRole("button", { name: "Terminar y guardar" }).click();
    await expect(page.getByText("No se pudo subir la grabación", { exact: false })).toBeVisible({
      timeout: 15_000,
    });
    expect(forms).toHaveLength(1);
    expect(forms[0].interrupted).toBeUndefined();
    // Uploaded as it ended: the server's clock is the one to trust.
    expect(forms[0].recorded_at).toBeUndefined();
    // The device knows the visit is whole, and whose it is.
    await expect.poll(async () => (await draftMeta(page, userId))?.complete).toBe(true);
    const kept = await draftMeta(page, userId);
    expect(kept?.accountId).toBe(userId);

    // The tab dies with the upload still failed; she comes back later.
    page.on("dialog", (dialog) => void dialog.accept());
    await page.reload();
    // She finished it: the notice says so, and not that it was cut (2026-12-15).
    await expect(
      page.getByText("Terminaste de grabar la consulta de Leo", { exact: false }),
    ).toBeVisible();
    await expect(page.getByText("se cortó", { exact: false })).toHaveCount(0);
    await page.getByRole("button", { name: "Subir la grabación", exact: true }).click();
    await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({
      timeout: 15_000,
    });
    expect(forms).toHaveLength(2);
    expect(forms[1].source).toBe("consulta");
    expect(forms[1].profile_id).toBe(profileId);
    expect(forms[1].interrupted).toBeUndefined();
    expect(forms[1].recorded_at).toBe(new Date(kept?.startedAt as number).toISOString());
    await expect.poll(() => draftCount(page)).toBe(0);
  });

  // The other half: a draft with no "complete" on it was cut (a reload, a
  // killed tab) or comes from a build that did not say, and still goes up
  // flagged, for the child it carries. The real reload is the test above
  // ("a reload mid-visit ..."); this is the draft an older build left.
  test("a draft that does not say she finished it still goes up as cut", async ({
    page,
    context,
  }) => {
    const [leo] = await seedAccount(page, context, ["Leo"]);
    await seedDraft(page, { profileId: leo, startedAt: Date.now() - 60_000 });
    const forms = await simulateUploads(page, [201]);
    await page.reload();
    await page.getByRole("button", { name: "Subir la grabación interrumpida" }).click();
    await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({
      timeout: 15_000,
    });
    expect(forms).toHaveLength(1);
    expect(forms[0].profile_id).toBe(leo);
    expect(forms[0].interrupted).toBe("true");
  });

  // A shared phone: the draft on the device is another account's. It is not
  // offered here, nothing of it is uploaded, and opening the recorder does not
  // delete it (its owner may still come back for it within the 7 days). The
  // check in the recorder was the only guard and no test held it.
  test("another account's draft is not offered, and stays on the device", async ({
    page,
    context,
  }) => {
    await seedAccount(page, context, ["Leo"]);
    const forms = await simulateUploads(page, [201]);
    await seedDraft(page, {
      accountId: crypto.randomUUID(),
      profileId: crypto.randomUUID(),
      startedAt: Date.now() - 60_000,
    });
    await page.reload();
    // The gate, not the offer to upload: were the draft offered, there would
    // be no consent box to tick.
    await page.getByRole("checkbox").check({ timeout: 30_000 });
    // Enabled only once the device check has answered: the draft was read.
    await expect(page.getByRole("button", { name: "Grabar", exact: true })).toBeEnabled({
      timeout: 60_000,
    });
    await expect(page.getByText("se cortó antes de subirse", { exact: false })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Subir la grabación interrumpida" })).toHaveCount(0);
    expect(forms).toHaveLength(0);
    expect(await draftCount(page)).toBe(3);
  });

  // Decided 2026-12-15. The browser held one draft, and a new recording cleared
  // it whoever it belonged to: on a shared phone the second mother's "Grabar"
  // erased the first one's visit, the only copy there was of it.
  test("another account recording on the same phone keeps the first one's visit", async ({
    page,
    context,
  }) => {
    await seedAccount(page, context, ["Leo"]);
    const first = await accountOf(page);
    const [leoCookie] = (await context.cookies()).filter((c) => c.name.includes("session-token"));
    await seedDraft(page, { accountId: first, profileId: null, startedAt: Date.now() - 60_000 });
    // And one an older build left for a family that is neither of the two.
    await seedDraft(page, { profileId: crypto.randomUUID(), startedAt: Date.now() - 60_000 });
    const others = (await draftKeys(page)).sort();
    expect(others).toHaveLength(6);

    await context.clearCookies();
    await seedAccount(page, context, ["Nora"]);
    const second = await accountOf(page);
    expect(second).not.toBe(first);
    const forms = await simulateUploads(page, [201]);
    await recordPastOneChunk(page, 8);
    expect((await draftKeys(page)).filter((k) => k.startsWith(`${second}/`)).length).toBeGreaterThan(1);
    await page.getByRole("button", { name: "Terminar y guardar" }).click();
    await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({
      timeout: 15_000,
    });
    expect(forms).toHaveLength(1);
    // Hers is gone with the upload; theirs is as it was.
    await expect.poll(async () => (await draftKeys(page)).sort()).toEqual(others);

    // The first one comes back for it.
    await context.clearCookies();
    await context.addCookies([leoCookie]);
    await page.goto("/es/dashboard/consulta/grabar");
    await expect(page.getByText("No sabemos de quién es", { exact: false })).toBeVisible();
  });

  // Nobody is left to come back for the draft of a deleted account, and the
  // other account's visit on that computer is not hers to erase.
  test("deleting the account takes its visit off the device and no other", async ({
    page,
    context,
  }) => {
    await seedAccount(page, context, ["Leo"]);
    const mine = await accountOf(page);
    const other = crypto.randomUUID();
    for (const accountId of [mine, other]) {
      await seedDraft(page, { accountId, profileId: null, startedAt: Date.now() - 60_000 });
    }
    const email = await page.evaluate(
      async () => (await (await fetch("/api/auth/session")).json()).user.email as string,
    );
    // Simulated: what is under test is what the browser does with the answer.
    await page.route("**/api/backend/users/me", (route) =>
      route.request().method() === "DELETE" ? route.fulfill({ status: 204 }) : route.continue(),
    );
    await page.goto("/es/dashboard/settings");
    await page.getByRole("checkbox", { name: "Entiendo que esto borra todo" }).check();
    await page.getByLabel("para confirmar", { exact: false }).fill(email);
    await page.getByRole("button", { name: "Eliminar mi cuenta definitivamente" }).click();
    await expect
      .poll(async () => (await draftKeys(page).catch(() => [])).map((k) => k.split("/")[0]), {
        timeout: 30_000,
      })
      .toEqual([other, other, other]);
  });

  // The draft's owner is the account. Its only identity used to be the child,
  // checked against the profile list: a visit recorded while that list could
  // not be read (it fails open to empty) carried no child, was never offered
  // again, and the next "Grabar" erased it. The draft is seeded as that
  // recording left it: her account, no child. Since 2026-12-15 she says whose it
  // is before it goes up (it went to the active child without a word).
  test("a draft with no child on it goes back to the account that recorded it", async ({
    page,
    context,
  }) => {
    const { cookie, userId } = await seedUserAndSessionCookie(
      `e2e-consulta-draft-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
    );
    await context.addCookies([cookie]);
    await page.goto("/es/dashboard/consulta/grabar");
    await expect(page.getByRole("button", { name: "Grabar", exact: true })).toBeVisible();
    await seedDraft(page, { accountId: userId, profileId: null, startedAt: Date.now() - 60_000 });
    const forms = await simulateUploads(page, [201]);
    await page.reload();

    const upload = page.getByRole("button", { name: "Subir la grabación interrumpida" });
    await expect(upload).toBeVisible();
    // No child to name: a sentence that says so, never "la consulta de  (...)".
    await expect(page.getByText("la consulta de", { exact: false })).toHaveCount(0);
    await expect(page.getByText("No sabemos de quién es", { exact: false })).toBeVisible();
    await expect(upload).toBeDisabled();
    expect(await draftCount(page)).toBe(3);

    const whose = page.getByRole("combobox", { name: "¿De quién es la consulta?" });
    await whose.selectOption({ label: "Mi perfil" });
    const picked = await whose.inputValue();
    await upload.click();
    await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({
      timeout: 15_000,
    });
    expect(forms).toHaveLength(1);
    expect(forms[0].source).toBe("consulta");
    expect(forms[0].profile_id).toBe(picked);
    // It was cut (nothing says she finished it), and it goes up as such.
    expect(forms[0].interrupted).toBe("true");
    await expect.poll(() => draftCount(page)).toBe(0);
  });

  async function accountOf(page: Page): Promise<string> {
    return page.evaluate(async () => {
      const session = await (await fetch("/api/auth/session")).json();
      return session.user.id as string;
    });
  }

  // Review of 2026-12-15: the child of the draft was deleted while the visit
  // waited on the device, and the transcript went into the active child's
  // record, her brother's, without a word.
  test("a visit whose child is gone asks whose it is and never goes to a sibling alone", async ({
    page,
    context,
  }) => {
    const [, nora] = await seedAccount(page, context, ["Leo", "Nora"]);
    await seedDraft(page, {
      accountId: await accountOf(page),
      profileId: crypto.randomUUID(),
      startedAt: Date.now() - 60_000,
      complete: true,
    });
    const forms = await simulateUploads(page, [201]);
    await page.reload();

    await expect(page.getByText("No sabemos de quién es", { exact: false })).toBeVisible();
    // She had finished this one, so its button does not call it interrupted.
    const upload = page.getByRole("button", { name: "Subir la grabación", exact: true });
    const whose = page.getByRole("combobox", { name: "¿De quién es la consulta?" });
    // Nobody is chosen for her, and nothing goes up until she chooses.
    await expect(whose).toHaveValue("");
    await expect(upload).toBeDisabled();
    expect(forms).toHaveLength(0);
    expect(await draftCount(page)).toBe(3);

    await whose.selectOption({ label: "Nora" });
    await upload.click();
    await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({
      timeout: 15_000,
    });
    expect(forms).toHaveLength(1);
    expect(forms[0].profile_id).toBe(nora);
    await expect.poll(() => draftCount(page)).toBe(0);
  });

  // The same, found out by the server: the child was deleted in another tab
  // after this page read the list. "Reintentar" would have sent the same id
  // for ever.
  test("an upload the API refuses because the child is gone asks whose it is", async ({
    page,
    context,
  }) => {
    const [leo, nora] = await seedAccount(page, context, ["Leo", "Nora"]);
    await seedDraft(page, {
      accountId: await accountOf(page),
      profileId: leo,
      startedAt: Date.now() - 60_000,
    });
    const forms = await simulateUploads(page, [404, 201]);
    await page.reload();
    const upload = page.getByRole("button", { name: "Subir la grabación interrumpida" });
    await upload.click();
    await expect(page.getByText("No sabemos de quién es", { exact: false })).toBeVisible();
    await expect(upload).toBeDisabled();
    expect(await draftCount(page)).toBe(3);

    await page
      .getByRole("combobox", { name: "¿De quién es la consulta?" })
      .selectOption({ label: "Nora" });
    await upload.click();
    await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({
      timeout: 15_000,
    });
    expect(forms.map((f) => f.profile_id)).toEqual([leo, nora]);
    // Still a cut visit: asking whose it is does not make it whole.
    expect(forms.map((f) => f.interrupted)).toEqual(["true", "true"]);
  });

  // Cut or finished, in her language; it used to be one line for both.
  for (const [locale, cut, finished] of [
    ["es", "se cortó antes de subirse", "Terminaste de grabar la consulta de Leo"],
    ["en", "stopped before it was uploaded", "You finished recording Leo’s visit"],
    ["fr", "s'est arrêté avant d'être envoyé", "Tu as terminé d’enregistrer la consultation de Leo"],
  ] as const) {
    test(`the notice tells a cut visit from one she finished (${locale})`, async ({
      page,
      context,
    }) => {
      const [leo] = await seedAccount(page, context, ["Leo"]);
      const accountId = await accountOf(page);
      const draft = { accountId, profileId: leo, startedAt: Date.now() - 60_000 };
      await seedDraft(page, draft);
      await page.goto(`/${locale}/dashboard/consulta/grabar`);
      await expect(page.getByText(cut, { exact: false })).toBeVisible();
      await expect(page.getByText(finished, { exact: false })).toHaveCount(0);

      await seedDraft(page, { ...draft, complete: true });
      await page.reload();
      await expect(page.getByText(finished, { exact: false })).toBeVisible();
      await expect(page.getByText(cut, { exact: false })).toHaveCount(0);
    });
  }

  // The question fits on her phone, in the three languages, and the page does
  // not move sideways.
  for (const [locale, label, discard] of [
    ["es", "¿De quién es la consulta?", "Descartarla"],
    ["en", "Whose visit is this?", "Discard it"],
    ["fr", "De qui est la consultation ?", "L'abandonner"],
  ] as const) {
    test(`the question whose visit it is fits at 360 px (${locale})`, async ({ page, context }) => {
      await page.setViewportSize({ width: 360, height: 740 });
      await seedAccount(page, context, ["Leo", "Nora"]);
      await seedDraft(page, {
        accountId: await accountOf(page),
        profileId: null,
        startedAt: Date.now() - 60_000,
      });
      await page.goto(`/${locale}/dashboard/consulta/grabar`);
      // While the device is still being read for a draft, the plain gate asks
      // the same question with a select of its own, and the recovered card
      // replaces it a moment later. CI on 2026-12-15 measured the first one as
      // it left (a null box). Only the recovered card has the discard button,
      // so it is the one measured here, and it is then the only select.
      await expect(page.getByRole("button", { name: discard })).toBeVisible();
      const whose = page.getByRole("combobox", { name: label });
      await expect(whose).toHaveCount(1);
      await expect(whose).toBeVisible();
      await expect
        .poll(async () => (await whose.boundingBox())?.height ?? 0)
        .toBeGreaterThanOrEqual(44);
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        ),
      ).toBeLessThanOrEqual(0);
    });
  }

  // Verification QA 2026-11-13: with 10 s chunks only, a reload at 15 s lost
  // the doctor's last answer and one at 6 s lost the whole visit. A chunk now
  // comes every second and one more when the page goes away, and what the
  // device kept must still be one file the pipeline can read.
  test("a reload 4 s in keeps every second, as one file that decodes", async ({ page, context }) => {
    const { cookie, userId } = await seedUserAndSessionCookie(
      `e2e-consulta-draft-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
    );
    await seedProfile(userId, { displayName: "Leo", dateOfBirth: isoMonthsAgo(9) });
    await context.addCookies([cookie]);
    let body: Buffer = Buffer.alloc(0);
    await page.route("**/api/backend/documents", async (route) => {
      body = route.request().postDataBuffer() ?? Buffer.alloc(0);
      return route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ id: "00000000-0000-0000-0000-0000000000d4", status: "processing" }),
      });
    });
    await page.route("**/api/backend/documents/*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id: "00000000-0000-0000-0000-0000000000d4", status: "ready" }),
      }),
    );
    await page.goto("/es/dashboard/consulta/grabar");
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Grabar" }).click();
    await expect(page.getByRole("status")).toContainText("Grabando");
    const began = Date.now();
    await page.waitForTimeout(4_000);
    page.on("dialog", (dialog) => void dialog.accept());
    const recorded = (Date.now() - began) / 1000;
    await page.reload();

    await page.getByRole("button", { name: "Subir la grabación interrumpida" }).click();
    await expect(page.getByText("Consulta guardada", { exact: false })).toBeVisible({ timeout: 15_000 });
    // The file part of the multipart body: after the part's blank line, up
    // to the CRLF before the next boundary.
    const raw = body.toString("latin1");
    const boundary = raw.slice(0, raw.indexOf("\r\n"));
    const start = raw.indexOf("\r\n\r\n", raw.indexOf('filename="')) + 4;
    const file = body.subarray(start, raw.indexOf(`\r\n${boundary}`, start));
    const seconds = await page.evaluate(async (b64) => {
      const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
      const audio = await new OfflineAudioContext(1, 1, 48_000).decodeAudioData(bytes.buffer);
      return audio.duration;
    }, file.toString("base64"));
    // About a second may be lost to a tab killed without warning; never more.
    expect(seconds).toBeGreaterThanOrEqual(recorded - 1.5);
  });

  test("hiding or leaving the page asks the recorder for the audio so far", async ({
    page,
    context,
  }) => {
    const { cookie, userId } = await seedUserAndSessionCookie(
      `e2e-consulta-draft-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
    );
    await seedProfile(userId, { displayName: "Leo", dateOfBirth: isoMonthsAgo(9) });
    await context.addCookies([cookie]);
    await page.addInitScript(() => {
      const w = window as unknown as { __requests: number };
      w.__requests = 0;
      const real = MediaRecorder.prototype.requestData;
      MediaRecorder.prototype.requestData = function (this: MediaRecorder) {
        w.__requests += 1;
        return real.call(this);
      };
    });
    await recordPastOneChunk(page);
    const requests = () => page.evaluate(() => (window as unknown as { __requests: number }).__requests);
    expect(await requests()).toBe(0);
    await page.evaluate(() => {
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
      document.dispatchEvent(new Event("visibilitychange"));
      delete (document as unknown as { visibilityState?: string }).visibilityState;
    });
    await expect.poll(requests).toBe(1);
    await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
    await expect.poll(requests).toBe(2);
    // Still recording: a flush is not a stop.
    await expect(page.getByRole("status")).toContainText("Grabando");
  });

  test("the kill switch leaves nothing of the visit on the device", async ({ page, context }) => {
    const { cookie, userId } = await seedUserAndSessionCookie(
      `e2e-consulta-draft-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
    );
    await seedProfile(userId, { displayName: "Leo", dateOfBirth: isoMonthsAgo(9) });
    await context.addCookies([cookie]);
    await page.route("**/api/backend/consent-events", (route) =>
      route.fulfill({ status: 201, contentType: "application/json", body: "{}" }),
    );

    await recordPastOneChunk(page);
    await page.getByRole("button", { name: "El profesional se opone" }).click();
    await page.getByRole("button", { name: "Toca otra vez para descartar la grabación" }).click();
    await expect(page.getByText("Grabación descartada", { exact: false })).toBeVisible();
    await expect.poll(() => draftCount(page)).toBe(0);
    await page.reload();
    await expect(page.getByRole("button", { name: "Grabar", exact: true })).toBeVisible();
    await page.waitForTimeout(1_000); // the draft is read right after mount
    await expect(page.getByText("se cortó antes de subirse", { exact: false })).toHaveCount(0);
  });
});

test("professionals page is public in 3 locales", async ({ page }) => {
  for (const locale of ["es", "en", "fr"]) {
    await page.goto(`/${locale}/profesionales`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    expect(page.url()).not.toContain("signin");
  }
});
