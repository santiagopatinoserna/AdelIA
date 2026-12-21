"use client";

import { Link, usePathname } from "@/lib/navigation";
import { useTranslations } from "next-intl";
import { FolderOpen, MessageCircleQuestion, PencilLine, Sprout } from "lucide-react";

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
// a guess any more. A fourth since 2026-12-21, "Día a día"
// (docs/specs/DIA_A_DIA.md), and the words still fit from md up.
export function DashboardSectionNav() {
  const pathname = usePathname();
  const t = useTranslations("dashboard");
  const items = [
    { href: "/dashboard", icon: PencilLine, label: t("navSave"), exact: true },
    { href: "/dashboard/overview", icon: FolderOpen, label: t("navHistory") },
    { href: "/dashboard/preguntar", icon: MessageCircleQuestion, label: t("navAsk") },
    { href: "/dashboard/dia-a-dia", icon: Sprout, label: t("navDaily") },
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
                  ? "flex items-center gap-1.5 rounded-lg bg-primary-tint px-2.5 py-1.5 text-primary-text ring-1 ring-primary-tint-line"
                  : "flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-ink-soft transition-colors group-hover/sec:bg-primary-tint group-hover/sec:text-primary-text-hover"
              }
            >
              {/* With four entries the icons do not fit a 768 px tablet beside
                  the words (34 px over, e2e/usability-findings, 2026-12-21):
                  below lg the word alone, which is what says where it goes. */}
              <it.icon className="hidden h-4 w-4 shrink-0 lg:block" strokeWidth={2} aria-hidden />
              <span className="text-sm font-medium">{it.label}</span>
            </span>
          </Link>
        );
      })}
    </nav>
  );
}
