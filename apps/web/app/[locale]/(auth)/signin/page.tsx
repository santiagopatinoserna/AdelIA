"use client";

import { useActionState } from "react";
import { useTranslations, useLocale } from "next-intl";
import { Mail, ShieldCheck, Loader2, MailCheck, AlertCircle } from "lucide-react";

import { sendMagicLink, type SignInState } from "./actions";

const initial: SignInState = { status: "idle" };

export default function SignInPage() {
  const t = useTranslations("signin");
  const locale = useLocale();
  const [state, action, pending] = useActionState(sendMagicLink, initial);

  return (
    // On a phone the form is the page: the card inside it took a fifth of the
    // width and centred everything 440 px down (December redesign, problem
    // 11). From sm it is the card in the middle of the canvas it was.
    <main className="flex min-h-[100dvh] justify-center px-5 pb-16 pt-10 sm:items-center sm:px-6 sm:py-16">
      <div className="w-full max-w-md">
        <div className="sm:rounded-[1.25rem] sm:border sm:border-line sm:bg-surface sm:p-10 sm:shadow-soft">
          <span className="font-display text-2xl font-semibold tracking-tight text-ink">
            Adel<span className="text-accent-text">IA</span>
          </span>

          {/* The entrance fade lives on the form, not on the card: the wordmark
              paints at full opacity on the first frame, so Chrome records a First
              Contentful Paint. A root that starts at opacity 0 (ad-rise) never did:
              Lighthouse aborted with NO_FCP and the page had no FCP/LCP field data. */}
          <div className="ad-rise">
            {state.status === "sent" ? (
              <div className="mt-6">
                <span className="inline-flex h-12 w-12 items-center justify-center rounded-2xl bg-primary-tint text-primary-text ring-1 ring-primary-tint-line">
                  <MailCheck className="h-6 w-6" strokeWidth={1.8} />
                </span>
                <h1 className="mt-4 text-balance font-display text-page text-ink">{t("sentTitle")}</h1>
                <p className="mt-3 text-base leading-relaxed text-ink-soft">
                  {t("sentBody", { email: state.email ?? "" })}
                </p>
                <form action={action} className="mt-6">
                  <input type="hidden" name="email" value={state.email ?? ""} />
                  <input type="hidden" name="locale" value={locale} />
                  <button
                    type="submit"
                    disabled={pending}
                    className="ad-btn ad-btn-ghost px-4 py-2 text-sm disabled:opacity-60"
                  >
                    {pending ? (
                      <Loader2 className="h-4 w-4 animate-spin" strokeWidth={2.2} />
                    ) : null}
                    {pending ? t("sending") : t("resend")}
                  </button>
                </form>
              </div>
            ) : (
              <>
                {/* The title, the field and «Enviarme el enlace» say how this
                    works; the sentence that told it again went (2026-12-26). */}
                <h1 className="mt-10 text-balance font-display text-page text-ink sm:mt-8">{t("heading")}</h1>

                <p className="mt-4 flex items-center gap-1.5 text-xs text-primary-text">
                  <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-primary-text" strokeWidth={2} />
                  {t("secure")}
                </p>

                <form action={action} className="mt-5 space-y-3">
                  <input type="hidden" name="locale" value={locale} />
                  {/* The field's name, not shown: the title says «email» and
                      the field shows an envelope and tu@email.com. */}
                  <label htmlFor="email" className="sr-only">
                    {t("emailLabel")}
                  </label>
                  <div className="relative">
                    <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-faint" strokeWidth={2} />
                    <input
                      id="email"
                      name="email"
                      type="email"
                      required
                      autoComplete="email"
                      inputMode="email"
                      autoCapitalize="off"
                      spellCheck={false}
                      placeholder={t("emailPlaceholder")}
                      className="min-h-12 w-full rounded-xl border border-line-control bg-surface py-2.5 pl-9 pr-3 text-base text-ink placeholder:text-ink-faint focus:border-primary-text"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={pending}
                    className="ad-btn ad-btn-primary ad-btn-lg w-full disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {pending ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" strokeWidth={2.2} />
                        {t("sending")}
                      </>
                    ) : (
                      t("sendMagicLink")
                    )}
                  </button>
                </form>

                {state.status === "error" && (
                  <p
                    role="alert"
                    className="mt-4 flex items-start gap-1.5 rounded-xl border border-error-tint-line bg-error-tint p-3 text-sm text-error-text"
                  >
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={2.2} />
                    {t("errorMsg")}
                  </p>
                )}

              </>
            )}
          </div>
        </div>
      </div>
    </main>
  );
}
