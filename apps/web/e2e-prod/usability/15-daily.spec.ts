import { expect, test } from "@playwright/test";

import budgets from "./budgets.json";
import {
  DAILY_FIRST_SCREEN,
  KEYBOARD_HEIGHT,
  LOCALES,
  PHONES,
  SCHEMES,
  type FirstScreen,
  type Issue,
  budgetKey,
  dailyReminderAdd,
  dailyReminderField,
  firstScreenMissing,
  overBudget,
  px,
  smallTargetIssues,
} from "./kit";
import {
  axeBlocking,
  errorIssues,
  firstScreen,
  firstScreenParts,
  issues,
  keyboardProblems,
  needGuest,
  note,
  openContext,
  record,
  screenIssues,
  settle,
  shot,
} from "./page";

// Día a día (/dashboard/dia-a-dia, docs/specs/DIA_A_DIA.md) with the battery's
// guest, at the three phone widths, light and dark, es/en/fr: the first
// screen (its budget, and the name, the age, the two figures and the game on
// it without scrolling), 44 px targets, covered controls, the keyboard over
// the reminder field, and axe.
//
// The page is read by scrolling, under a fixed bottom bar. A control is
// checked for covers where she would press it, in the middle of the screen,
// not where the fold happens to cut it; and its links count as targets even
// inside a sentence, because they are its actions (kit.smallTargets). On
// 2026-12-26 Hermes measured three of them under 44 px: «Anotar» (24 px; it
// only shows with vaccines pending, today in French as «Les noter»),
// «Cuéntamelo» (18 px) and the link to CDC's page (18 px in English, two
// lines of 41 px in Spanish and French). These checks fail until the web
// fixes them; that is what they are for.
//
// Nothing here writes: no line is ticked and no reminder is added (the field
// is focused, never filled or sent), and the page asks no model. A write to
// /daily would be aborted in the browser and fail the check. The lines to
// tick are measured too, as rows (see below).

const BUDGETS = budgets as Record<string, FirstScreen>;

for (const v of PHONES) {
  for (const locale of LOCALES) {
    for (const scheme of SCHEMES) {
      const tag = `${v.name}.${locale}.${scheme}`;

      test(`15.${tag} Día a día de la invitada`, async ({ browser, baseURL }) => {
        needGuest();
        const { context, page, guard, errors } = await openContext(browser, {
          viewport: v, scheme, locale, guest: true, baseURL: baseURL!,
        });
        const writes: string[] = [];
        await context.route("**/api/backend/daily/**", (route) => {
          const req = route.request();
          if (req.method() === "GET" || req.method() === "HEAD") return route.fallback();
          writes.push(`${req.method()} ${new URL(req.url()).pathname}`);
          return route.abort("blockedbyclient");
        });
        try {
          await page.goto(`/${locale}/dashboard/dia-a-dia`);
          await expect(page.getByTestId("daily-glance")).toBeVisible();
          await settle(page);
          const where = `daily.${tag}`;

          const fs = await firstScreen(page);
          record({ type: "metric", section: "first-screen", key: where, values: { ...fs } });
          await shot(page, `15-daily-${v.name}-${locale}-${scheme}`);
          const key = budgetKey("daily", v, locale);
          const found: Issue[] = overBudget(fs, BUDGETS[key], key).map((detail) => ({
            kind: "budget" as const, where: key, detail,
          }));
          const { seen, limit } = await firstScreenParts(page, DAILY_FIRST_SCREEN);
          for (const name of firstScreenMissing(seen, limit))
            found.push({ kind: "first-screen-missing", where, detail: `${name} no cabe entero en la primera pantalla` });

          // axe on the page as she lands.
          const blocking = await axeBlocking(page);
          record({
            type: "metric", section: "a11y", key: where,
            values: { serio_o_critico: blocking.length, reglas: blocking.map((b) => `${b.id} (${b.nodes})`).join(" ") },
          });
          found.push(...blocking.map((b) => ({ kind: "a11y" as const, where, detail: `${b.id}: ${b.help}` })));

          // The next age's list opened too: its lines are pressed with the same thumb.
          const coming = page.getByTestId("daily-coming");
          if ((await coming.count()) > 0 && !(await coming.evaluate((d) => (d as HTMLDetailsElement).open)))
            await coming.locator(":scope > summary").click();
          await settle(page);
          found.push(...(await screenIssues(page, where, { scroll: true, countInline: true })));
          // A line to tick is a row whose real checkbox is invisible and covers
          // it whole (components/daily-board.tsx, Row): the probe leaves out
          // what has no opacity, so the rows are measured here, as the box
          // she presses.
          const rows = await page.locator("main input[type=checkbox]").evaluateAll((els) =>
            els
              .filter((el) => !el.closest("details:not([open]), [hidden]") && el.getBoundingClientRect().width > 1)
              .map((el) => {
                const r = el.getBoundingClientRect();
                const label = (el.closest("label") as HTMLElement | null)?.innerText ?? "casilla";
                return {
                  name: label.replace(/\s+/g, " ").trim().slice(0, 48),
                  x: r.left, y: r.top + scrollY, width: r.width, height: r.height, inline: false,
                };
              }),
          );
          found.push(...smallTargetIssues(rows, where));
          const lowest = rows.length ? px(Math.min(...rows.map((r) => r.height))) : "-";
          record({ type: "metric", section: "daily-rows", key: where, values: { lineas: rows.length, mas_baja_px: lowest } });
          note(`${rows.length} líneas para marcar, la más baja de ${lowest} px`);

          const kb = await keyboardProblems(
            page, dailyReminderField(locale), v, KEYBOARD_HEIGHT(v), [dailyReminderAdd(locale)],
            scheme === "light" ? `15-daily-${v.name}-${locale}-keyboard` : undefined,
          );
          found.push(...kb.map((detail) => ({ kind: "keyboard-covers" as const, where, detail })));
          found.push(...errorIssues(errors, where));
          issues(found);
          expect.soft(guard.modelRequests, "answering-path requests").toEqual([]);
          expect.soft(writes, "nothing ticked or added on Día a día").toEqual([]);
          expect(found, where).toEqual([]);
        } finally {
          await context.close();
        }
      });
    }
  }
}
