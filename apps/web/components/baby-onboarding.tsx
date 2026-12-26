"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { Baby, Loader2 } from "lucide-react";

import { onboarding } from "@/lib/api-client-browser";
import {
  BirthFields,
  EMPTY_BIRTH,
  birthErrorKey,
  needsBirthDate,
  readBirth,
} from "@/components/birth-fields";
import { todayInAppZone } from "@/lib/dates";

// Three questions, asked once, before the panel (audit 4.3). Between the magic
// link and the first useful pixel there used to be a credit card and nothing
// about the child, so every age-gated clinical rule ran blind: the "under 3
// months with a fever" red flag could not fire, the lab ranges compared a
// newborn against adult values, and the briefing header printed "0 años".
//
// Skippable on purpose, and the skip is one tap: a parent arriving at 3 a.m.
// with a feverish baby has to reach the app first and answer forms later. The
// agent asks for the date of birth again, in context, when it needs it.
//
// What she was measured at birth (weight, length, head, weeks) sits folded
// under the three questions: one line until she opens it, so the screen asks
// no more than before of the mother who has no report at hand
// (ADELIA_SIMPLE.md, point 2). The hint under the date went the same day: the
// subtitle already says what the date is for, and it said it twice.
export function BabyOnboardingForm({ locale }: { locale: string }) {
  const t = useTranslations("onboarding");
  const tBirth = useTranslations("birth");
  const router = useRouter();
  const [name, setName] = useState("");
  const [dob, setDob] = useState("");
  const [sex, setSex] = useState("");
  const [birth, setBirth] = useState(EMPTY_BIRTH);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // `max` on the date input blocks the picker; this blocks a typed value.
  // A date of birth in the future makes the age unknown, which silently
  // switches off every age-gated rule instead of failing loudly.
  // Her today, not UTC's: in the hour after midnight in Madrid a baby born
  // that day was "in the future".
  const today = todayInAppZone();

  function leave() {
    router.replace(`/${locale}/dashboard`);
    // The dashboard layout reads the onboarding status server-side; without
    // a refresh the cached RSC payload would bounce her straight back here.
    router.refresh();
  }

  async function handleSave() {
    if (busy) return;
    const trimmed = name.trim();
    if (!trimmed) {
      setError(t("errorName"));
      return;
    }
    if (dob && dob > today) {
      setError(t("errorFutureDob"));
      return;
    }
    const atBirth = readBirth(birth);
    if (atBirth.invalid) {
      setError(tBirth(birthErrorKey(atBirth.invalid)));
      return;
    }
    if (!dob && needsBirthDate(atBirth.payload)) {
      setError(tBirth("errorNeedsDob"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onboarding.complete({
        display_name: trimmed,
        date_of_birth: dob || null,
        sex: (sex || null) as "M" | "F" | "other" | null,
        ...atBirth.payload,
      });
      leave();
    } catch {
      setError(t("errorGeneric"));
      setBusy(false);
    }
  }

  async function handleSkip() {
    if (busy) return;
    setBusy(true);
    try {
      await onboarding.skip();
    } catch {
      // Never trap her here over a failed bookkeeping call: the screen is
      // optional, so a network hiccup must not become a locked door. She
      // will simply be asked once more next time.
    }
    leave();
  }

  return (
    <form
      // On a phone the form is the page, not a card inside it: the card took
      // 50 px of a 390 px width (December redesign, problem 11). From sm it is
      // a card again, on a canvas that has room around it.
      className="space-y-5 sm:rounded-[1.25rem] sm:border sm:border-line sm:bg-surface sm:p-7 sm:shadow-soft"
      onSubmit={(e) => {
        e.preventDefault();
        handleSave();
      }}
    >
      <div>
        <label htmlFor="baby-name" className="block text-[0.9375rem] font-medium text-ink">
          {t("nameLabel")}
        </label>
        <input
          id="baby-name"
          type="text"
          autoComplete="off"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder={t("namePlaceholder")}
          maxLength={128}
          className="ad-field mt-1.5 min-h-12 w-full px-3.5 py-2.5 text-base"
        />
      </div>

      <div>
        <label htmlFor="baby-dob" className="block text-[0.9375rem] font-medium text-ink">
          {t("dobLabel")}
        </label>
        <input
          id="baby-dob"
          type="date"
          max={today}
          value={dob}
          onChange={(e) => setDob(e.target.value)}
          className="ad-field mt-1.5 min-h-12 w-full px-3.5 py-2.5 text-base"
        />
      </div>

      <div>
        <label htmlFor="baby-sex" className="block text-[0.9375rem] font-medium text-ink">
          {t("sexLabel")}
        </label>
        <select
          id="baby-sex"
          value={sex}
          onChange={(e) => setSex(e.target.value)}
          className="ad-field mt-1.5 min-h-12 w-full px-3.5 py-2.5 text-base"
        >
          <option value="">{t("sexUnset")}</option>
          <option value="M">{t("sexMale")}</option>
          <option value="F">{t("sexFemale")}</option>
          <option value="other">{t("sexOther")}</option>
        </select>
      </div>

      <BirthFields value={birth} onChange={setBirth} idPrefix="baby-birth" />

      {error && (
        <p
          role="alert"
          className="rounded-xl border border-error-tint-line bg-error-tint p-3 text-sm text-error-text"
        >
          {error}
        </p>
      )}

      <div className="flex flex-col gap-2 sm:flex-row-reverse sm:items-center">
        <button
          type="submit"
          disabled={busy}
          className="ad-btn ad-btn-primary ad-btn-lg w-full px-6 disabled:opacity-60 sm:w-auto"
        >
          {busy ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" strokeWidth={2} />
              {t("saving")}
            </>
          ) : (
            <>
              <Baby className="h-4 w-4" strokeWidth={2} />
              {t("submit")}
            </>
          )}
        </button>
        <button
          type="button"
          onClick={handleSkip}
          disabled={busy}
          // A way out, not a second choice of the same weight: «Guardar y
          // entrar» is the one action of the screen.
          className="ad-btn ad-btn-quiet w-full px-5 text-base disabled:opacity-60 sm:w-auto"
        >
          {t("skip")}
        </button>
      </div>

      <p className="text-sm text-ink-soft">{t("privacy")}</p>
    </form>
  );
}
