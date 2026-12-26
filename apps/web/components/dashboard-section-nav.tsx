"use client";

import { Link, usePathname } from "@/lib/navigation";
import { useTranslations } from "next-intl";
import { FolderOpen, MessageCircleQuestion, PencilLine } from "lucide-react";

// The menu in the top bar, from md up; the phone has the same three as tabs
// (MobileBottomNav), since this bar has no room there.
//
// Three entries, the three things AdelIA does (docs/specs/ADELIA_SIMPLE.md,
// "Quitar antes de añadir"): Guardar, Historial, Preguntar. It listed six
// sections (chat, summaries, questionnaire, consult mode, import, insights),
// as bare icons below lg because six labels did not fit. What still does
// something for her is under the "Más" of the Guardar screen
// (components/agent/panel-more.tsx); the reference lookups (genomics, trials,
// drugs, codes) are switched off: their pages are intact and nothing links to
// them. With three there is room for the words at every width, so no entry is
// a guess any more.
export function DashboardSectionNav() {
  const pathname = usePathname();
  const t = useTranslations("dashboard");
  const items = [
    { href: "/dashboard", icon: PencilLine, label: t("navSave"), exact: true },
    { href: "/dashboard/overview", icon: FolderOpen, label: t("navHistory") },
    { href: "/dashboard/preguntar", icon: MessageCircleQuestion, label: t("navAsk") },
  ];

  return (
    <nav aria-label={t("sectionsLabel")} className="hidden items-center gap-0.5 md:flex">
      {items.map((it) => {
        const active = it.exact ? pathname === it.href : pathname.startsWith(it.href);
        return (
          // The link is the 44 px box she presses; the pill inside is what
          // she sees (usability run, 2026-11-11: the bare icons were 28x28
          // targets on a tablet).
          <Link
            key={it.href}
            href={it.href}
            aria-current={active ? "page" : undefined}
            className="group/sec flex min-h-[44px] shrink-0 items-center justify-center rounded-lg"
          >
            <span
              className={
                active
                  ? "flex items-center gap-2 rounded-full bg-primary-tint px-3.5 py-2 text-primary-text"
                  : "flex items-center gap-2 rounded-full px-3.5 py-2 text-ink-soft transition-colors duration-150 group-hover/sec:bg-surface-2 group-hover/sec:text-ink"
              }
            >
              <it.icon className="h-4 w-4 shrink-0" strokeWidth={active ? 2.2 : 2} aria-hidden />
              <span className={`text-[0.9375rem] ${active ? "font-semibold" : "font-medium"}`}>{it.label}</span>
            </span>
          </Link>
        );
      })}
    </nav>
  );
}
