"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Blocks, Check, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { openGuestSpace } from "@/lib/guest-space";
import { cn } from "@/lib/utils";

// Día a día on the landing (December redesign, item 3 of the brief): the
// landing did not show it, and it is the part of AdelIA for bringing a child
// up, not for health (docs/specs/DIA_A_DIA.md). What it is in one line, how
// it looks in a small picture of its first screen, and the real page with
// Lucía one tap away, through the same guest space as "Grabar la consulta".
//
// The picture says only what the page has: the child's name and age, the two
// counts with their marks and the game of the day. No number is drawn, since
// how many lines Lucía's guest has ticked is not known here, and the game is a
// real idea of CDC's list of four months (4.tip13), the list a five-month-old
// reads, in the words the page shows (CDC's English, AdelIA's Spanish and
// French). It is a picture: hidden from a screen reader, which gets the line
// and the button.
//
// Below the landing's first screen on a phone, never in it, and after the
// cookie banner; beside the question on a desktop, under Lucía's story.
//
// 2026-12-26 («hay que leer demasiado», docs/specs/MENOS_LEER_2026-12.md): the
// line under the name said in twenty words what the picture under it shows,
// so it is a screen reader's now (the picture is hidden from one), and the
// game in the picture is the first sentence of the idea; the page has it whole.

// The two counts of the page, as its own pills draw them.
const PILL = "flex min-h-9 items-center gap-1.5 rounded-lg border px-2.5 text-ink";
const MARK = "grid h-4 w-4 place-items-center rounded-full";

export function LandingDaily({
  name,
  age,
  hasSession,
}: {
  name: string | null;
  age: string | null;
  hasSession: boolean;
}) {
  const t = useTranslations("home");
  const td = useTranslations("daily");
  const tDash = useTranslations("dashboard");
  const tDemo = useTranslations("demo");
  const locale = useLocale();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function open() {
    if (busy) return;
    setBusy(true);
    setFailed(false);
    if (await openGuestSpace(locale, hasSession)) {
      window.location.assign(`/${locale}/dashboard/dia-a-dia`);
      return;
    }
    setBusy(false);
    setFailed(true);
  }

  return (
    <section aria-labelledby="landing-daily-title" data-testid="landing-daily" className="min-w-0">
      <h2 id="landing-daily-title" className="font-sans text-section font-semibold text-ink">
        {tDash("navDaily")}
      </h2>
      <p className="sr-only">{t("dailyLine")}</p>

      <div
        aria-hidden
        className="mt-3 rounded-[1.25rem] border border-line bg-surface p-4 shadow-soft"
      >
        {name && (
          <p className="flex items-baseline gap-2">
            <span className="font-display text-2xl leading-none text-ink">{name}</span>
            {age && <span className="text-sm text-ink-soft">{age}</span>}
          </p>
        )}
        <div className={cn("flex gap-2 text-sm", name && "mt-3")}>
          <span className={cn(PILL, "border-primary-tint-line bg-primary-tint")}>
            <span className={cn(MARK, "bg-primary-text text-surface")}>
              <Check className="h-2.5 w-2.5" strokeWidth={3.5} />
            </span>
            {td("tabKnows")}
          </span>
          <span className={cn(PILL, "border-line")}>
            <span className={cn(MARK, "border-2 border-line-control")} />
            {td("tabLearn")}
          </span>
        </div>
        <div className="mt-3 rounded-xl border border-primary-tint-line bg-primary-tint p-3.5">
          <p className="flex items-center gap-1.5 text-[0.9375rem] font-semibold text-ink">
            <Blocks className="h-4 w-4 shrink-0 text-primary-text" strokeWidth={2} />
            {td("playTitle")}
          </p>
          <p className="mt-1.5 text-sm leading-relaxed text-ink">{t("dailyGame")}</p>
        </div>
      </div>

      <Button
        data-testid="landing-daily-open"
        onClick={() => void open()}
        disabled={busy}
        aria-busy={busy}
        className="mt-4 w-full sm:w-auto"
      >
        {busy && <Loader2 className="h-4 w-4 motion-safe:animate-spin" aria-hidden />}
        {hasSession || !name ? t("dailyOpen") : t("dailyTry", { name })}
      </Button>
      {failed && (
        <p role="alert" className="mt-2 text-sm leading-relaxed text-error-text">
          {tDemo("errorUnavailable")}
        </p>
      )}
    </section>
  );
}
