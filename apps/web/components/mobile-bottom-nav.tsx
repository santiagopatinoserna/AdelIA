"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { FolderOpen, MessageCircleQuestion, PencilLine } from "lucide-react";

import { Link, usePathname } from "@/lib/navigation";
import { useRecordingGuard } from "@/lib/recording-guard";

// A text field with focus is where the on-screen keyboard shows up. With
// `interactive-widget=resizes-content` the viewport shrinks to the keyboard's
// top edge, so a fixed bottom bar would sit right over the field.
function isTextField(el: Element | null): boolean {
  if (!(el instanceof HTMLElement)) return false;
  if (el.isContentEditable || el.tagName === "TEXTAREA") return true;
  if (el.tagName !== "INPUT") return false;
  return !["checkbox", "radio", "file", "button", "submit", "reset", "range", "color"].includes(
    (el as HTMLInputElement).type,
  );
}

// Mobile-only bottom tab bar. The horizontal section nav in the header is
// desktop-only (on a 390px viewport it gets squeezed to zero width between
// the logo and the right-side controls), which left phones with no way to
// reach any section. Thumb-reachable tabs are the fix, not a hamburger: the
// primary device for this product is a phone held one-handed.
//
// Three tabs, the three things AdelIA does (docs/specs/ADELIA_SIMPLE.md,
// "Quitar antes de añadir"): Guardar, Historial, Preguntar. It had five, and
// two of them were other doors to what "Guardar" does now from its one field:
// "Subir" is the clip, "Consulta" is the record button above the greeting.
// "Ajustes" is the gear of the top bar. Everything else is under the "Más"
// of the Guardar screen (components/agent/panel-more.tsx).
export function MobileBottomNav() {
  const pathname = usePathname();
  const t = useTranslations("dashboard");
  const { active: recording } = useRecordingGuard();
  const [keyboard, setKeyboard] = useState(false);

  // Keyboard = a text field has focus AND the visual viewport actually
  // shrank. Focus alone is not it: a physical/Bluetooth keyboard never
  // shrinks the viewport, and Android's Back key closes the keyboard while
  // the field keeps focus (no focusout), which left the bar hidden and the
  // shell's bottom padding gone until a tap outside. `full` is the tallest
  // height seen with no field focused; a rotation or pinch-zoom (new width)
  // starts a new baseline. Without visualViewport: the focus heuristic.
  useEffect(() => {
    const vv = window.visualViewport;
    const size = () => ({ w: vv?.width ?? window.innerWidth, h: vv?.height ?? window.innerHeight });
    let { w: width, h: full } = size();
    const update = () => {
      const { w, h } = size();
      if (w !== width) {
        width = w;
        full = h;
      }
      const focused = isTextField(document.activeElement);
      if (!focused) full = Math.max(full, h);
      // 120px: a browser toolbar collapsing on scroll moves the viewport by
      // 50-100px; the smallest on-screen keyboard is well over 200px.
      setKeyboard(focused && (vv ? full - h > 120 : true));
    };
    // focusout fires with activeElement already on <body>; the next frame
    // shows whether focus moved to another field (no flicker) or left.
    const onFocusOut = () => requestAnimationFrame(update);
    document.addEventListener("focusin", update);
    document.addEventListener("focusout", onFocusOut);
    vv?.addEventListener("resize", update);
    window.addEventListener("resize", update);
    update();
    return () => {
      document.removeEventListener("focusin", update);
      document.removeEventListener("focusout", onFocusOut);
      vv?.removeEventListener("resize", update);
      window.removeEventListener("resize", update);
    };
  }, []);

  // html.kb-open: the layout's bottom padding and the chat canvases drop the
  // space reserved for this bar (globals.css) while it is hidden.
  useEffect(() => {
    document.documentElement.classList.toggle("kb-open", keyboard);
    return () => document.documentElement.classList.remove("kb-open");
  }, [keyboard]);

  const items = [
    { href: "/dashboard", icon: PencilLine, label: t("navSave"), exact: true },
    { href: "/dashboard/overview", icon: FolderOpen, label: t("navHistory") },
    { href: "/dashboard/preguntar", icon: MessageCircleQuestion, label: t("navAsk") },
  ];

  return (
    <nav
      aria-label={t("sectionsLabel")}
      data-nav-lock
      data-locked={recording ? "" : undefined}
      hidden={keyboard}
      className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-surface-3/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md md:hidden"
    >
      {/* Where she is, at a glance: the active tab has a pine pill behind its
          icon and a heavier label, not only another colour (December
          redesign, problem 9). The pill is drawn, the link stays the whole
          third of the bar. */}
      <div className="flex h-14 items-stretch justify-around">
        {items.map((it) => {
          const active = it.exact ? pathname === it.href : pathname.startsWith(it.href);
          return (
            <Link
              key={it.href}
              href={it.href}
              aria-current={active ? "page" : undefined}
              className={`group/tab flex min-w-0 flex-1 flex-col items-center justify-center gap-1 ${
                active ? "text-primary-text" : "text-ink-soft"
              }`}
            >
              {/* A div, not a span: the label is the one span of a tab
                  (e2e/simple-menu measures it). */}
              <div
                aria-hidden
                className={`flex h-7 w-14 items-center justify-center rounded-full transition-colors duration-150 ${
                  active ? "bg-primary-tint" : "group-active/tab:bg-surface-2"
                }`}
              >
                <it.icon className="h-5 w-5" strokeWidth={active ? 2.2 : 1.9} />
              </div>
              <span className={`truncate text-xs leading-none ${active ? "font-semibold" : "font-medium"}`}>
                {it.label}
              </span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
