"use client";

import { useTranslations } from "next-intl";

// What the discharge report says about the day she was born: weight, length,
// head circumference and the week of the pregnancy (ADELIA_SIMPLE.md, point 2).
// The API stores the three measurements as notes dated on her birthday, so the
// curve starts where her life did, and the weeks decide whether her percentiles
// are read at the corrected age (services/birth.py, agent/pediatrics.growth_age).
//
// All four are optional and none is asked for by default: the form that holds
// them keeps them folded. A mother with the baby in her arms answers three
// questions; the one with the report at hand opens this.

export type BirthDraft = { weight: string; length: string; head: string; weeks: string };
export type BirthField = keyof BirthDraft;

export const EMPTY_BIRTH: BirthDraft = { weight: "", length: "", head: "", weeks: "" };

export type BirthPayload = {
  birth_weight_g?: number;
  birth_length_cm?: number;
  birth_head_cm?: number;
  gestational_weeks?: number;
};

// The same limits the API enforces (services/birth.py, models.GESTATIONAL_WEEKS_*).
// Checked here too so she is told which box to look at, not a bare "could not save".
const LIMITS: Record<BirthField, readonly [number, number]> = {
  weight: [300, 7000],
  length: [20, 65],
  head: [15, 45],
  weeks: [22, 44],
};

// Under this, a weight was typed in kilos. No newborn weighs 20 g and none
// weighs 20 kg, so the two ways of writing it never meet.
const KILOS_BELOW = 20;

// "3,25", "3.25", "50 cm", "3250 g": the figure, or null when it is not one.
function figure(text: string): number | null {
  const clean = text.trim().replace(/\s+/g, "").replace(/[a-z]+\.?$/i, "").replace(",", ".");
  if (!/^\d+(\.\d+)?$/.test(clean)) return null;
  return Number(clean);
}

// Grams, however she wrote it. The report says "3250 g" or "3,250 kg", and in
// Spain "3.250" is both three thousand grams and three kilos and a quarter:
// every reading gives the same baby.
function grams(text: string): number | null {
  const n = figure(text);
  if (n === null) return null;
  return Math.round(n < KILOS_BELOW ? n * 1000 : n);
}

// Completed weeks. A Spanish report writes weeks and days, "32+4": thirty-two
// weeks and four days, which is 32 completed. The days are dropped, not rounded:
// the corrected age counts completed weeks (agent/pediatrics.growth_age).
function weeks(text: string): number | null {
  const clean = text.trim().replace(/\s+/g, "").replace(/[a-z]+\.?$/i, "");
  const m = /^(\d{1,2})(?:\+[0-6])?$/.exec(clean);
  return m ? Number(m[1]) : null;
}

function within(field: BirthField, n: number | null): n is number {
  return n !== null && n >= LIMITS[field][0] && n <= LIMITS[field][1];
}

// What to send, or the first box that does not hold a believable value.
export function readBirth(
  draft: BirthDraft,
): { payload: BirthPayload; invalid: null } | { payload: null; invalid: BirthField } {
  const payload: BirthPayload = {};
  if (draft.weight.trim()) {
    const g = grams(draft.weight);
    if (!within("weight", g)) return { payload: null, invalid: "weight" };
    payload.birth_weight_g = g;
  }
  if (draft.length.trim()) {
    const cm = figure(draft.length);
    if (!within("length", cm)) return { payload: null, invalid: "length" };
    payload.birth_length_cm = cm;
  }
  if (draft.head.trim()) {
    const cm = figure(draft.head);
    if (!within("head", cm)) return { payload: null, invalid: "head" };
    payload.birth_head_cm = cm;
  }
  if (draft.weeks.trim()) {
    const w = weeks(draft.weeks);
    if (!within("weeks", w)) return { payload: null, invalid: "weeks" };
    payload.gestational_weeks = w;
  }
  return { payload, invalid: null };
}

// A measurement is a note dated on her birthday, so it needs the birthday.
// The weeks alone do not: they are a fact about her, not a note.
export function needsBirthDate(payload: BirthPayload): boolean {
  return (
    payload.birth_weight_g !== undefined ||
    payload.birth_length_cm !== undefined ||
    payload.birth_head_cm !== undefined
  );
}

const ERROR_KEY: Record<BirthField, string> = {
  weight: "errorWeight",
  length: "errorLength",
  head: "errorHead",
  weeks: "errorWeeks",
};

export function birthErrorKey(field: BirthField): string {
  return ERROR_KEY[field];
}

// "tel" for the weeks: the one numeric keyboard of a phone that has a plus sign.
const BOXES: { field: BirthField; label: string; placeholder: string; mode: "decimal" | "tel" }[] = [
  { field: "weight", label: "weight", placeholder: "3250", mode: "decimal" },
  { field: "length", label: "length", placeholder: "50", mode: "decimal" },
  { field: "head", label: "head", placeholder: "34,5", mode: "decimal" },
  { field: "weeks", label: "weeks", placeholder: "40", mode: "tel" },
];

// Folded: one line on the form until she opens it. `text` inputs with a
// numeric keyboard, not `type="number"`: Safari drops "34,5" from a number
// input without a word, and a comma is how she writes it.
export function BirthFields({
  value,
  onChange,
  idPrefix,
}: {
  value: BirthDraft;
  onChange: (next: BirthDraft) => void;
  idPrefix: string;
}) {
  const t = useTranslations("birth");
  return (
    <details className="group" data-testid="birth-fields">
      <summary className="flex min-h-[44px] cursor-pointer list-none items-center text-sm font-medium text-primary-text [&::-webkit-details-marker]:hidden">
        <span className="mr-1.5 inline-block transition-transform group-open:rotate-90" aria-hidden>
          ›
        </span>
        {t("summary")}
      </summary>
      <div className="mt-2 grid grid-cols-2 gap-3">
        {BOXES.map(({ field, label, placeholder, mode }) => (
          <div key={field}>
            <label htmlFor={`${idPrefix}-${field}`} className="block text-xs font-medium text-ink">
              {t(label)}
            </label>
            <input
              id={`${idPrefix}-${field}`}
              type="text"
              inputMode={mode}
              autoComplete="off"
              value={value[field]}
              onChange={(e) => onChange({ ...value, [field]: e.target.value })}
              placeholder={placeholder}
              maxLength={12}
              className="ad-field mt-1 min-h-[44px] w-full px-3 py-2 text-sm"
            />
          </div>
        ))}
      </div>
      <p className="mt-2 text-xs text-ink-faint">{t("hint")}</p>
    </details>
  );
}
