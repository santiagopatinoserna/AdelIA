"use client";
import { createContext, useCallback, useContext, useRef, useState } from "react";

import { today } from "@/lib/api-client-browser";
import type { TodayDTO } from "@/lib/api-endpoints";
import { OnProfileSwitch } from "@/lib/profile-context";
import { TodayLine } from "./today-card";

// "Hoy" for the child she is looking at. The page renders the default child's
// line on the server; this keeps that exact line in the first
// render (`initial`, no effect, nothing fetched on mount) and replaces it only
// when she picks another child, by asking GET /today for that child through
// the same /api/backend proxy as every other per-child read in the browser.
//
// While the other child's day loads there is no line: Nora's vaccines under
// "¿Cómo está Adel?" would be the misattribution the line is scoped to avoid.
// A child with nothing due gets no line, as on the server, and a failed read
// leaves none either: fail-open to nothing, like the page.
const TodayCtx = createContext<TodayDTO | null>(null);

export function TodayFollowsChild({
  initial,
  locale,
  children,
}: {
  initial: TodayDTO | null;
  locale: string;
  children: React.ReactNode;
}) {
  const [shown, setShown] = useState<TodayDTO | null>(initial);
  // Only the latest tap may fill the line: Adel then Leo in quick succession
  // must not end on Adel's day because his answer came back last.
  const latest = useRef(0);
  const onSwitch = useCallback(
    (profileId: string) => {
      const mine = ++latest.current;
      setShown(null);
      today(locale, profileId)
        .then((day) => {
          if (latest.current === mine) setShown(day);
        })
        .catch(() => {});
    },
    [locale],
  );
  return (
    <OnProfileSwitch onSwitch={onSwitch}>
      <TodayCtx.Provider value={shown}>{children}</TodayCtx.Provider>
    </OnProfileSwitch>
  );
}

// Where the canvas places the line (under the greeting).
export function TodaySlot() {
  const day = useContext(TodayCtx);
  return day ? <TodayLine profileId={day.profile_id} name={day.name} line={day.line} /> : null;
}
