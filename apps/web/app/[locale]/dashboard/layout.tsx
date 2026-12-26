import { auth } from "@/lib/auth";
import { redirect } from "next/navigation";
import { getLocale, getTranslations } from "next-intl/server";
import { Settings } from "lucide-react";

import { Link } from "@/lib/navigation";
import { LocaleSwitcher } from "@/components/locale-switcher";
import { DashboardSectionNav } from "@/components/dashboard-section-nav";
import { MobileBottomNav } from "@/components/mobile-bottom-nav";
import { CommandPalette } from "@/components/command-palette";
import { OnlineStatus } from "@/components/online-status";
import { RecordingGuardProvider } from "@/lib/recording-guard";
import { buttonVariants } from "@/components/ui/button";

// Persistent chrome for every authenticated page: wordmark (→ dashboard),
// the three-entry menu, language and settings. Sub-pages used to render bare,
// with no way to navigate, switch locale, or get home — this gives the app a
// consistent shell.
//
// No upload button here any more (docs/specs/ADELIA_SIMPLE.md, "Quitar antes
// de añadir"): a file goes in through the clip of the one field on "Guardar".
// The button was a second door to the same thing, and on the phone the
// strongest shape of the top bar. /dashboard/upload is intact; Historial's
// "upload the last report" card opens it, until there is a first document.
export default async function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const locale = await getLocale();
  const session = await auth();
  if (!session) redirect(`/${locale}/signin`);

  // The paywall gate moved to dashboard/(paid)/layout.tsx, one level down.
  // It has to skip /dashboard/settings: that screen holds "export my data"
  // and "delete my account", and a mother who cancels must keep both (GDPR
  // art. 17 and 20). Redirecting from here sent her to /billing from settings
  // too, and /billing links nowhere back. Session and chrome stay here, so
  // settings keeps its header and navigation.

  const t = await getTranslations("dashboard");

  // RecordingGuardProvider: while a consult is being recorded every link,
  // tab and switch in this shell asks before leaving (see lib/recording-guard).
  return (
    <RecordingGuardProvider>
    <div className="flex min-h-[100dvh] flex-col">
      <OnlineStatus />
      <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center justify-between gap-4 border-b border-line/70 bg-canvas/85 px-3 backdrop-blur-md md:px-6">
        <div data-nav-lock className="flex min-w-0 items-center gap-6">
          {/* min-h 44px: a touch target like every other control of the shell. */}
          <Link
            href="/dashboard"
            className="inline-flex min-h-[44px] items-center px-2 font-display text-xl font-semibold tracking-tight text-ink md:px-0"
          >
            Adel<span className="text-accent-text">IA</span>
          </Link>
          <DashboardSectionNav />
        </div>
        <div data-nav-lock className="flex shrink-0 items-center gap-1">
          {/* Search and language stay off the phone: keeping them here
              squeezed the section nav (and even the logo) to zero width on a
              390px viewport, and the language pill alone took 174px of it.
              The language is in Settings there. */}
          <div className="hidden sm:block">
            <CommandPalette />
          </div>
          {/* The native picker of the landing, not three buttons with the
              current one filled in pine: the colour of acting was spent on
              the language, the strongest shape of the bar (December redesign,
              problem 8). The three stay one tap away. */}
          <div className="hidden md:block">
            <LocaleSwitcher current={locale} compact />
          </div>
          {/* At every width since the tab bar went down to three: "Ajustes"
              was its fifth tab, and export, erasure, the language and signing
              out must stay one tap from any screen (GDPR art. 17 and 20).
              `ad-btn-icon` is a 44 px box; the aria-label is its name. No
              outline: on a phone it was the heaviest thing on the bar. */}
          <Link
            href="/dashboard/settings"
            aria-label={t("settingsLink")}
            data-testid="settings-link"
            className={buttonVariants({ variant: "quiet", size: "icon" })}
          >
            <Settings className="h-5 w-5" strokeWidth={1.9} aria-hidden />
          </Link>
        </div>
      </header>
      {/* Matches the tab bar's h-14 PLUS its safe-area padding — plain pb-14
          left the last element hidden behind the bar on notched iPhones.
          `ad-mobile-shell`: the padding drops while the on-screen keyboard
          has a text field focused (html.kb-open, set by MobileBottomNav). */}
      <div className="ad-mobile-shell flex-1 pb-[calc(3.5rem+env(safe-area-inset-bottom))] md:pb-0">{children}</div>
      <MobileBottomNav />
    </div>
    </RecordingGuardProvider>
  );
}
