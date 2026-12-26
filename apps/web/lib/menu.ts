import { FolderOpen, MessageCircleQuestion, PencilLine, Sprout, type LucideIcon } from "lucide-react";

// The menu of an account, one list for the phone's tab bar (MobileBottomNav)
// and the desktop header (DashboardSectionNav), so the two cannot drift.
//
// Four entries since 2026-12-26 (docs/specs/MENOS_LEER_2026-12.md). The first
// is named by what is done there, «Anotar» («Guardar» did not say it; French
// had been «Noter» since the 15th). Día a día, the screen meant for every day,
// was a row under the «Más» of the home and a parent had to look for it: it is
// the fourth tab now, after the three that were already there, so nothing a
// parent had learnt moved. Its icon is the palette's (components/command-palette).
export type MenuEntry = {
  href: string;
  icon: LucideIcon;
  /** Key in the `dashboard` namespace. */
  key: "navSave" | "navHistory" | "navAsk" | "navDaily";
  /** Only this path, not the paths under it (the home is the prefix of all). */
  exact?: boolean;
};

export const MENU: readonly MenuEntry[] = [
  { href: "/dashboard", icon: PencilLine, key: "navSave", exact: true },
  { href: "/dashboard/overview", icon: FolderOpen, key: "navHistory" },
  { href: "/dashboard/preguntar", icon: MessageCircleQuestion, key: "navAsk" },
  { href: "/dashboard/dia-a-dia", icon: Sprout, key: "navDaily" },
];

export function isCurrent(entry: MenuEntry, pathname: string): boolean {
  return entry.exact ? pathname === entry.href : pathname.startsWith(entry.href);
}
