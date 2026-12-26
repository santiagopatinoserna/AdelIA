"use client";

import { enrichment } from "@/lib/api-client-browser";
import type { Profile } from "@/lib/enrichment-types";

// Whose Historial this is, when she has more than one child: a pill each, the
// one on screen marked. The page is drawn on the server for one child, and
// until 2026-12-14 that was always the account's default with no way to change
// it here: with her newborn as the default she got the first-run welcome and
// could not reach her older child's record from this page.
//
// A pill stores her pick as the default first and then loads the page with the
// child in the address. Stored first, because the load re-seeds the active
// child from the default (lib/profile-context) and a request still in flight
// is dropped by the navigation; in the address, so the page shows that child
// even if storing failed. A page load, not a soft navigation: see the months
// row below it.
//
// `path` is the page the pills reload: Historial unless said, and Día a día
// (2026-12-21), which is drawn for one child the same way.
export function HistoryChildren({
  profiles,
  current,
  locale,
  label,
  path = "overview",
}: {
  profiles: Pick<Profile, "id" | "display_name">[];
  current: string | null;
  locale: string;
  label: string;
  path?: "overview" | "dia-a-dia";
}) {
  return (
    <nav
      aria-label={label}
      className="-mx-5 mt-4 flex gap-2 overflow-x-auto px-5 pb-1 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:overflow-visible sm:px-0 [&::-webkit-scrollbar]:hidden"
    >
      {profiles.map((p) => {
        const href = `/${locale}/dashboard/${path}?profile=${p.id}`;
        return (
          <a
            key={p.id}
            href={href}
            aria-current={p.id === current ? "page" : undefined}
            className={`ad-pill shrink-0 ${p.id === current ? "!border-primary-text font-semibold" : ""}`}
            onClick={(e) => {
              if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
              e.preventDefault();
              enrichment
                .setDefaultProfile(p.id)
                .catch(() => {})
                .finally(() => window.location.assign(href));
            }}
          >
            {p.display_name}
          </a>
        );
      })}
    </nav>
  );
}
