import { expect, test } from "@playwright/test";

import es from "../messages/es.json";
import { waitHydrated } from "./utils/ask";
import { seedUserAndSessionCookie } from "./utils/session";

// The `data-testid`s the production suites look for (e2e-prod), asked for
// after the usability run of 2026-12-26: the field and the send button of the
// panel, the gear of the top bar and the erase zone of Settings. They were
// found by class or by the words on them, and a reworded label failed a check
// on a page that worked. Here each hook is held on the control it names, so a
// redesign that drops one fails in CI and not after a deploy. Nothing is sent
// and nothing is erased.

test("the panel's field and send button, the gear and the erase zone carry their hooks", async ({ browser }) => {
  const { cookie } = await seedUserAndSessionCookie(
    `e2e-hooks-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@adelia.test`,
  );
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await context.addCookies([cookie]);
  const page = await context.newPage();

  await page.goto("/es/dashboard");
  const field = page.getByTestId("agent-field");
  await waitHydrated(field);
  await expect(field).toHaveAttribute("aria-label", es.agent.inputLabel);
  // The send button exists only with something typed: an empty field ends in
  // the microphone. Typed, never sent.
  await field.fill("Ha dormido bien");
  const send = page.getByTestId("agent-send");
  await expect(send).toHaveAttribute("aria-label", es.agent.send);
  await expect(send).toBeEnabled();

  const gear = page.getByRole("banner").getByTestId("settings-link");
  await expect(gear).toHaveAttribute("aria-label", es.dashboard.settingsLink);
  await expect(gear).toHaveAttribute("href", "/es/dashboard/settings");

  await page.goto("/es/dashboard/settings");
  const danger = page.getByTestId("settings-danger");
  await expect(danger.getByRole("heading", { level: 2 })).toHaveText(es.settings.dangerTitle);
  const ack = danger.getByTestId("settings-delete-ack");
  await expect(ack).toHaveAttribute("type", "checkbox");
  await expect(ack).not.toBeChecked();
  await expect(danger.getByTestId("settings-delete-confirm")).toHaveAttribute("type", "text");
  const erase = danger.getByTestId("settings-delete");
  await expect(erase).toHaveText(es.settings.deleteButton);
  await expect(erase).toBeDisabled();
  await context.close();
});
