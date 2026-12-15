import { expect, type APIRequestContext } from "@playwright/test";
import { Pool } from "pg";
import { SignJWT } from "jose";
import { encode } from "next-auth/jwt";

// Mint a REAL Auth.js session cookie: same encode + AUTH_SECRET the app
// uses, so nothing test-specific ships in production code. The user row is
// seeded directly in Postgres (FK target for everything user-scoped).

const COOKIE_NAME = "authjs.session-token";

function env(name: string, fallback?: string): string {
  const v = process.env[name] ?? fallback;
  if (v === undefined) throw new Error(`${name} not set for e2e`);
  return v;
}

// The link the magic-link email would carry, for an inbox the test cannot
// read. Auth.js stores sha256(token + AUTH_SECRET) and the callback hashes the
// token it receives the same way, so this walks the real sign-in: the adapter
// creates the user on first use, exactly as for a mother clicking the email.
export async function magicLinkPath(email: string, callbackPath: string): Promise<string> {
  const { createHash, randomBytes } = await import("node:crypto");
  const token = randomBytes(16).toString("hex");
  const hashed = createHash("sha256").update(`${token}${env("AUTH_SECRET")}`).digest("hex");
  const pool = new Pool({
    host: env("POSTGRES_HOST", "localhost"),
    port: Number(env("POSTGRES_PORT", "5434")),
    user: env("POSTGRES_USER", "adelia"),
    password: env("POSTGRES_PASSWORD", "adelia_dev"),
    database: env("POSTGRES_DB", "adelia"),
  });
  await pool.query(
    `INSERT INTO verification_tokens (identifier, token, expires)
     VALUES ($1, $2, now() + interval '15 minutes')`,
    [email, hashed],
  );
  await pool.end();
  const q = new URLSearchParams({ callbackUrl: callbackPath, token, email });
  return `/api/auth/callback/resend?${q}`;
}

export async function seedUserAndSessionCookie(email: string) {
  const pool = new Pool({
    host: env("POSTGRES_HOST", "localhost"),
    port: Number(env("POSTGRES_PORT", "5434")),
    user: env("POSTGRES_USER", "adelia"),
    password: env("POSTGRES_PASSWORD", "adelia_dev"),
    database: env("POSTGRES_DB", "adelia"),
  });
  // Seed with an active trial: dashboard routes redirect to /billing unless
  // subscription_status is in {"trialing", "active"} (see
  // apps/api/adelia/routers/billing.py ACTIVE_STATUSES). Without this, every
  // dashboard-gated e2e test hits the Stripe paywall screen instead of the
  // page under test.
  // onboarded_at is stamped on purpose: a seeded e2e user stands for an
  // EXISTING account, and dashboard/layout.tsx sends an account that has
  // never been asked about the baby to /{locale}/onboarding before the panel
  // (audit 4.3). Without this every dashboard spec would land on the
  // onboarding screen instead of the page under test. The onboarding e2e
  // seeds its own user with onboarded_at NULL.
  const { rows } = await pool.query(
    `INSERT INTO users (email, subscription_status, trial_end, onboarded_at)
     VALUES ($1, 'trialing', now() + interval '30 days', now())
     ON CONFLICT (email) DO UPDATE
       SET email = EXCLUDED.email,
           subscription_status = EXCLUDED.subscription_status,
           trial_end = EXCLUDED.trial_end,
           onboarded_at = EXCLUDED.onboarded_at
     RETURNING id`,
    [email],
  );
  await pool.end();
  const userId: string = rows[0].id;

  const secret = env("AUTH_SECRET");
  const rawJwt = await new SignJWT({ sub: userId, email })
    .setProtectedHeader({ alg: "HS256" })
    .setIssuedAt()
    .setExpirationTime("1h")
    .sign(new TextEncoder().encode(secret));

  const sessionToken = await encode({
    token: { sub: userId, email, rawJwt },
    secret,
    salt: COOKIE_NAME,
  });

  return {
    userId,
    cookie: {
      name: COOKIE_NAME,
      value: sessionToken,
      domain: "localhost",
      path: "/",
      httpOnly: true,
      sameSite: "Lax" as const,
      secure: false,
    },
  };
}

type Seeded = Awaited<ReturnType<typeof seedUserAndSessionCookie>>;

// Takes a seeded account out the way a mother would, "Eliminar mi cuenta":
// her rows go in one transaction and her files leave MinIO right after, which
// is something deleting rows from here could not do. Then it looks, because a
// cleanup that stopped working says nothing.
export async function eraseSeededAccount(
  request: APIRequestContext,
  { userId, cookie }: Seeded,
): Promise<void> {
  const res = await request.delete("/api/backend/users/me", {
    headers: { Cookie: `${cookie.name}=${cookie.value}` },
  });
  expect(res.status()).toBe(204);
  const pool = new Pool({
    host: env("POSTGRES_HOST", "localhost"),
    port: Number(env("POSTGRES_PORT", "5434")),
    user: env("POSTGRES_USER", "adelia"),
    password: env("POSTGRES_PASSWORD", "adelia_dev"),
    database: env("POSTGRES_DB", "adelia"),
  });
  try {
    // A tombstone is dropped only once its file is gone from storage.
    await expect
      .poll(
        async () =>
          (
            await pool.query(
              `SELECT (SELECT count(*) FROM users WHERE id = $1)
                    + (SELECT count(*) FROM documents WHERE user_id = $1)
                    + (SELECT count(*) FROM blob_tombstones WHERE s3_key LIKE $2) AS left`,
              [userId, `users/${userId}/%`],
            )
          ).rows[0].left,
        { timeout: 30_000 },
      )
      .toBe("0");
  } finally {
    await pool.end();
  }
}
