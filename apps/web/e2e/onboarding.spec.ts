import { expect, test } from "@playwright/test";
import { Pool } from "pg";

import { seedUserAndSessionCookie } from "./utils/session";

// Audit 4.3: between the magic link and the first useful pixel there was a
// credit card and not one question about the baby, so the age-gated clinical
// rules (fever under 3 months, paediatric lab bands, growth percentiles, the
// briefing header) all ran without a date of birth.
//
// seedUserAndSessionCookie stamps `onboarded_at`, because a seeded user stands
// for an existing account; these tests clear it to get a genuinely new one.

function pgPool() {
  return new Pool({
    host: process.env.POSTGRES_HOST ?? "localhost",
    port: Number(process.env.POSTGRES_PORT ?? "5434"),
    user: process.env.POSTGRES_USER ?? "adelia",
    password: process.env.POSTGRES_PASSWORD ?? "adelia_dev",
    database: process.env.POSTGRES_DB ?? "adelia",
  });
}

async function makeBrandNewAccount(tag: string) {
  const { userId, cookie } = await seedUserAndSessionCookie(
    `e2e-onboarding-${tag}-${Date.now()}@adelia.test`,
  );
  const db = pgPool();
  await db.query("UPDATE users SET onboarded_at = NULL WHERE id = $1", [userId]);
  await db.end();
  return { userId, cookie };
}

async function readProfile(userId: string) {
  const db = pgPool();
  const { rows } = await db.query(
    `SELECT display_name, relationship, date_of_birth, sex, is_default
       FROM profiles WHERE user_id = $1 AND deleted_at IS NULL
       ORDER BY created_at DESC LIMIT 1`,
    [userId],
  );
  const { rows: userRows } = await db.query(
    "SELECT onboarded_at FROM users WHERE id = $1",
    [userId],
  );
  await db.end();
  return { profile: rows[0], onboardedAt: userRows[0]?.onboarded_at };
}

test("a brand new account meets the three baby questions before the panel", async ({
  browser,
}) => {
  const { userId, cookie } = await makeBrandNewAccount("gate");
  const context = await browser.newContext();
  await context.addCookies([cookie]);
  const page = await context.newPage();

  await page.goto("/es/dashboard");
  await expect(page).toHaveURL(/\/es\/onboarding$/);

  // Three fields, and nothing else to fill in.
  await expect(page.getByLabel("Nombre del bebé")).toBeVisible();
  await expect(page.getByLabel("Fecha de nacimiento")).toBeVisible();
  await expect(page.getByLabel("Sexo")).toBeVisible();

  await page.getByLabel("Nombre del bebé").fill("Adel");
  await page.getByLabel("Fecha de nacimiento").fill("2025-03-01");
  await page.getByLabel("Sexo").selectOption("M");
  await page.getByRole("button", { name: "Guardar y entrar" }).click();

  await page.waitForURL(/\/es\/dashboard$/, { timeout: 30_000 });

  const { profile, onboardedAt } = await readProfile(userId);
  expect(profile.relationship).toBe("child");
  expect(profile.display_name).toBe("Adel");
  expect(profile.is_default).toBe(true);
  expect(onboardedAt).not.toBeNull();

  // Asked once: coming back does not put the screen in her way again.
  await page.goto("/es/dashboard");
  await expect(page).toHaveURL(/\/es\/dashboard$/);
  await context.close();
});

test("the screen is skippable and stays skipped", async ({ browser }) => {
  const { userId, cookie } = await makeBrandNewAccount("skip");
  const context = await browser.newContext();
  await context.addCookies([cookie]);
  const page = await context.newPage();

  await page.goto("/es/dashboard");
  await expect(page).toHaveURL(/\/es\/onboarding$/);
  await page.getByRole("button", { name: "Ahora no" }).click();
  await page.waitForURL(/\/es\/dashboard$/, { timeout: 30_000 });

  const { onboardedAt } = await readProfile(userId);
  expect(onboardedAt).not.toBeNull();

  await page.goto("/es/dashboard");
  await expect(page).toHaveURL(/\/es\/dashboard$/);
  await context.close();
});

test("the screen speaks the three languages", async ({ browser }) => {
  for (const [locale, heading] of [
    ["es", /De quién vamos a cuidar/],
    ["en", /Who are we looking after/],
    ["fr", /De qui allons-nous prendre soin/],
  ] as const) {
    const { cookie } = await makeBrandNewAccount(`i18n-${locale}`);
    const context = await browser.newContext();
    await context.addCookies([cookie]);
    const page = await context.newPage();
    await page.goto(`/${locale}/dashboard`);
    await expect(page).toHaveURL(new RegExp(`/${locale}/onboarding$`));
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
    await context.close();
  }
});

// From birth (docs/specs/ADELIA_SIMPLE.md, point 2). The baby screen takes what
// the discharge report says about the day she was born. Folded, so the three
// questions above stay three; saved as notes dated on her birthday, so her
// curve starts where her life did; and the weeks of the pregnancy decide the
// age her growth is read at. Against the REAL API, no model anywhere.

const PHONE = { width: 390, height: 844 };

// A calendar day in Madrid, `daysAgo` days back: the zone the form and the API
// both read "today" in.
function madridDay(daysAgo: number): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Madrid", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(new Date(Date.now() - daysAgo * 86_400_000));
}

async function readBirthNotes(userId: string) {
  const db = pgPool();
  const { rows } = await db.query(
    `SELECT kind, value, unit, source, timed,
            to_char(observed_at AT TIME ZONE 'Europe/Madrid', 'YYYY-MM-DD HH24:MI') AS at
       FROM observations WHERE user_id = $1 ORDER BY kind`,
    [userId],
  );
  const { rows: profiles } = await db.query(
    "SELECT gestational_weeks FROM profiles WHERE user_id = $1 AND deleted_at IS NULL",
    [userId],
  );
  await db.end();
  return { notes: rows, weeks: profiles.map((p) => p.gestational_weeks) };
}

test("what she measured at birth is saved on her birthday, and a preterm age reads corrected", async ({
  browser,
}) => {
  const { userId, cookie } = await makeBrandNewAccount("birth");
  const context = await browser.newContext({ viewport: PHONE, isMobile: true, hasTouch: true });
  await context.addCookies([cookie]);
  const page = await context.newPage();
  // 100 days old: three months by the calendar. Born at 35 weeks she was due
  // 35 days later, 65 days ago: two months corrected. Both hold on any date.
  const born = madridDay(100);

  await page.goto("/es/onboarding");
  // Folded: the boxes are not in her way until she asks for them.
  await expect(page.getByLabel("Peso (g)")).toBeHidden();
  await page.getByText("Datos al nacer (opcional)").click();

  await page.getByLabel("Nombre del bebé").fill("Vera");
  await page.getByLabel("Fecha de nacimiento").fill(born);
  await page.getByLabel("Sexo").selectOption("F");
  // In kilos with a comma, as the report prints it: it is stored to the gram.
  await page.getByLabel("Peso (g)").fill("2,45");
  await page.getByLabel("Talla (cm)").fill("46,5");
  await page.getByLabel("Perímetro craneal (cm)").fill("32");
  await page.getByLabel("Semanas de gestación").fill("35");
  await page.getByRole("button", { name: "Guardar y entrar" }).click();
  await page.waitForURL(/\/es\/dashboard$/, { timeout: 30_000 });

  const { notes, weeks } = await readBirthNotes(userId);
  expect(weeks).toEqual([35]);
  const atBirth = { source: "profile", timed: false, at: `${born} 12:00` };
  expect(notes).toEqual([
    { kind: "head", value: 32, unit: "cm", ...atBirth },
    { kind: "length", value: 46.5, unit: "cm", ...atBirth },
    { kind: "weight", value: 2.45, unit: "kg", ...atBirth },
  ]);

  // The line under the greeting says both ages, the calendar one first.
  await expect(page.getByTestId("growth-mark")).toHaveText(
    "3 meses · 2 meses de edad corregida",
  );

  // And Historial holds the three, under the month she was born.
  await page.goto(`/es/dashboard/overview?month=${born.slice(0, 7)}`);
  for (const line of ["Peso: 2,45 kg", "Talla: 46,5 cm", "Perímetro craneal: 32 cm"]) {
    await expect(page.getByText(line, { exact: true })).toBeVisible();
  }
  await context.close();
});

test("a measurement at birth without a birthday, or out of range, saves nothing and says which", async ({
  browser,
}) => {
  const { userId, cookie } = await makeBrandNewAccount("birth-guard");
  const context = await browser.newContext({ viewport: PHONE, isMobile: true, hasTouch: true });
  await context.addCookies([cookie]);
  const page = await context.newPage();

  await page.goto("/es/onboarding");
  // The form's own alert: Next keeps a second, empty one for route changes.
  const formError = page.locator('form [role="alert"]');
  await page.getByLabel("Nombre del bebé").fill("Vera");
  await page.getByText("Datos al nacer (opcional)").click();
  await page.getByLabel("Peso (g)").fill("3250");
  await page.getByRole("button", { name: "Guardar y entrar" }).click();
  // A note needs a day to sit on, and the only day it can be is her birthday.
  await expect(formError).toHaveText(
    "Para guardar lo que midió al nacer hace falta la fecha de nacimiento.",
  );

  await page.getByLabel("Fecha de nacimiento").fill(madridDay(10));
  // 30 is neither grams nor kilos of a newborn.
  await page.getByLabel("Peso (g)").fill("30");
  await page.getByRole("button", { name: "Guardar y entrar" }).click();
  await expect(formError).toHaveText(
    "El peso al nacer va en gramos, entre 300 y 7000.",
  );
  await expect(page).toHaveURL(/\/es\/onboarding$/);

  const { profile } = await readProfile(userId);
  expect(profile).toBeUndefined();
  expect((await readBirthNotes(userId)).notes).toEqual([]);

  // Corrected, it goes through: 3250 g is the same baby as 3,25 kg.
  await page.getByLabel("Peso (g)").fill("3250");
  await page.getByRole("button", { name: "Guardar y entrar" }).click();
  await page.waitForURL(/\/es\/dashboard$/, { timeout: 30_000 });
  const saved = await readBirthNotes(userId);
  expect(saved.notes.map((n) => [n.kind, n.value, n.unit])).toEqual([["weight", 3.25, "kg"]]);
  // Born at term or with no weeks given: one age, as before.
  expect(saved.weeks).toEqual([null]);
  await expect(page.getByTestId("growth-mark")).toHaveText("10 días");
  await context.close();
});

test("the weeks go in as the report writes them, 32+4, and the completed ones are kept", async ({
  browser,
}) => {
  const { userId, cookie } = await makeBrandNewAccount("birth-weeks");
  const context = await browser.newContext({ viewport: PHONE, isMobile: true, hasTouch: true });
  await context.addCookies([cookie]);
  const page = await context.newPage();

  await page.goto("/es/onboarding");
  await page.getByLabel("Nombre del bebé").fill("Vera");
  await page.getByText("Datos al nacer (opcional)").click();
  const weeks = page.getByLabel("Semanas de gestación");
  // The phone's keyboard for this box has to have the plus sign in it.
  await expect(weeks).toHaveAttribute("inputmode", "tel");
  // A week has seven days: 32+9 is a slip, and so is half a week.
  for (const slip of ["32+9", "32,5", "18+2"]) {
    await weeks.fill(slip);
    await page.getByRole("button", { name: "Guardar y entrar" }).click();
    await expect(page.locator('form [role="alert"]')).toHaveText(
      "Las semanas de gestación van de 22 a 44, sin decimales.",
    );
  }
  await weeks.fill("32 + 4");
  await page.getByRole("button", { name: "Guardar y entrar" }).click();
  await page.waitForURL(/\/es\/dashboard$/, { timeout: 30_000 });
  expect((await readBirthNotes(userId)).weeks).toEqual([32]);
  await context.close();
});
