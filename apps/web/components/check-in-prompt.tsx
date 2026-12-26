"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Sparkles, X } from "lucide-react";

import { CHECKIN_PROMPTS, checkinCookie } from "@/lib/checkin";
import { Link } from "@/lib/navigation";

// A proactive "panel that asks you things": when a mom comes back after a
// while, surface one rotating check-in so her baby's record stays current.
// The page decides `initialIndex` on the server from the cookie (lib/checkin),
// so the card is already in the HTML: no post-hydration insertion, no layout
// shift. Acknowledging writes the cookie for the next visit.
export function CheckInPrompt({ initialIndex }: { initialIndex: number }) {
  const t = useTranslations("checkin");
  const [idx, setIdx] = useState<number | null>(initialIndex);

  if (idx === null) return null;
  const prompt = CHECKIN_PROMPTS[idx % CHECKIN_PROMPTS.length];

  function ack() {
    document.cookie = checkinCookie(idx! + 1);
    setIdx(null);
  }

  // One quiet line over the title (December redesign, problem 5): it was an
  // amber box with a filled pine button, the loudest thing on a page that is
  // for reading her record. The words and the way there are the same; the link
  // is a word, not a second primary action.
  return (
    <div className="-mt-2 mb-5 flex items-center gap-2.5 text-[0.9375rem] leading-snug text-ink-soft">
      <Sparkles className="h-4 w-4 shrink-0 text-accent-text" strokeWidth={2} aria-hidden />
      <p className="min-w-0 flex-1">
        {t(prompt.key)}{" "}
        <Link
          href={prompt.href}
          onClick={ack}
          className="ad-tap-inline font-semibold text-primary-text underline decoration-primary-tint-line underline-offset-4 hover:text-primary-text-hover"
        >
          <span>{t(`${prompt.key}Cta`)}</span>
        </Link>
      </p>
      <button
        type="button"
        onClick={ack}
        aria-label={t("dismiss")}
        className="ad-btn ad-btn-quiet ad-btn-icon -mr-2 shrink-0"
      >
        <X className="h-4 w-4" strokeWidth={2} aria-hidden />
      </button>
    </div>
  );
}
