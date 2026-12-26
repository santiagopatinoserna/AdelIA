"use client";
import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Loader2, Mic, Paperclip, Send, Square } from "lucide-react";
import { ClinicalDisclaimer } from "@/components/clinical-disclaimer";
import { joinDictation, useVoxtralDictation } from "@/hooks/use-voxtral-dictation";
import { useEarlyAsk } from "@/lib/early-ask";
import { Link } from "@/lib/navigation";
import { useActiveProfile } from "@/lib/profile-context";
import { UPLOAD_ACCEPT, uploadDocument } from "@/lib/upload-document";

// One field for everything (docs/specs/ADELIA_SIMPLE.md, point 3): she writes,
// dictates or attaches a file here, and has nowhere else to look for.
//
// - The clip sends a file through the upload the app already had
//   (lib/upload-document.ts), filed under the child she has open.
// - The microphone records and Voxtral transcribes (hooks/use-voxtral-dictation,
//   shared with Modo Consulta). What stays is the text in the field, which she
//   reads and sends herself.
//
// Three controls, as before the clip: with the field empty the last one is the
// microphone, with text in it the send button. A fourth 44 px button cut the
// field's hint at 360 px in the three languages (e2e/usability-findings 5).

// One quiet line above the field, only while there is something to say.
type Note = { kind: "status" | "alert"; text: string; href?: string };

export function AgentInput({ onSubmit, onStop, disabled, placeholder }: {
  onSubmit: (text: string) => void; onStop: () => void; disabled: boolean; placeholder?: string;
}) {
  const t = useTranslations("agent");
  const tUpload = useTranslations("upload");
  const { activeId } = useActiveProfile();
  const [input, setInput] = useState("");
  const [attaching, setAttaching] = useState(false);
  const [note, setNote] = useState<Note | null>(null);
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const alive = useRef(true);

  // Her voice into the field, after what she had typed (hooks/use-voxtral-dictation).
  const { supported: micSupported, phase: mic, toggle: toggleMic } = useVoxtralDictation({
    onText: (said) => setInput((typed) => joinDictation(typed, said)),
    onNote: setNote,
  });

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  async function attach(file: File) {
    if (attaching) return;
    setAttaching(true);
    setNote({ kind: "status", text: t("attachUploading", { name: file.name }) });
    const result = await uploadDocument(file, activeId);
    if (!alive.current) return;
    setAttaching(false);
    if (!result.ok) {
      setNote({ kind: "alert", text: tUpload(result.error) });
      return;
    }
    setNote({
      kind: "status",
      text: t("attachDone", { name: file.name }),
      href: result.id ? `/dashboard/documents/${result.id}` : "/dashboard/overview",
    });
  }

  function submit(value = input) {
    const text = value.trim(); if (!text) return; onSubmit(text); setInput("");
  }
  // What she wrote or sent before hydration (lib/early-ask.ts).
  useEarlyAsk("panel", fieldRef, setInput, submit);

  // The last control: the microphone while the field is empty or she is
  // dictating, the send button once there is something to send.
  const showMic = micSupported && (mic !== "idle" || !input.trim());

  // The field sits on the canvas, as wide as the column above it, in one
  // capsule (globals.css `.ad-composer`): clip, words, micro or send. The
  // clip and the micro have no box of their own; only «send» is filled, the
  // one thing to press once there is something to send.
  return (
    <div className="px-2.5 pb-2 pt-2 sm:px-5 md:px-0 md:pb-4">
    {note && (
      <p role={note.kind === "alert" ? "alert" : "status"} data-testid="field-note"
        className={`mb-2 flex items-start gap-2 px-2 text-sm ${note.kind === "alert" ? "text-error-text" : "text-ink-soft"}`}>
        <span className="min-w-0 flex-1 break-words">{note.text}</span>
        {note.href && (
          <Link href={note.href} className="shrink-0 font-medium text-primary-text underline">
            {t("attachSee")}
          </Link>
        )}
      </p>
    )}
    {/* gap-1 and a narrow textarea padding: at 360 px «Demande-en plus à ce
        sujet» was cut by a few pixels (usability run, 2026-11-11). */}
    <div data-early-scope className="ad-composer">
      <button type="button" onClick={() => fileRef.current?.click()} disabled={attaching}
        aria-label={t("attach")} data-testid="attach-file"
        className="ad-btn ad-btn-quiet ad-btn-icon shrink-0 disabled:opacity-60">
        {attaching
          ? <Loader2 className="h-5 w-5 animate-spin" aria-hidden />
          : <Paperclip className="h-5 w-5" strokeWidth={1.9} aria-hidden />}
      </button>
      <input ref={fileRef} type="file" accept={UPLOAD_ACCEPT} hidden tabIndex={-1}
        data-testid="attach-input"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) void attach(file);
          e.target.value = ""; // the same file can be chosen again after an error
        }} />
      <textarea ref={fieldRef} data-early-ask="panel" data-testid="agent-field" suppressHydrationWarning
        value={input} onChange={(e) => setInput(e.target.value)} rows={1}
        placeholder={placeholder ?? t("placeholder")} aria-label={t("inputLabel")}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }} />
      {disabled ? (
        <button type="button" onClick={onStop} aria-label={t("stop")} className="ad-btn ad-btn-ghost ad-btn-icon shrink-0">
          <Square className="h-4 w-4" aria-hidden />
        </button>
      ) : showMic ? (
        <button type="button" onClick={() => void toggleMic()} aria-pressed={mic === "recording"}
          aria-label={mic === "recording" ? t("listenStop") : t("listen")}
          disabled={mic === "starting" || mic === "transcribing"} data-testid="dictate"
          className={`ad-btn ad-btn-icon shrink-0 disabled:opacity-60 ${mic === "recording" ? "ad-btn-accent" : "ad-btn-quiet"}`}>
          {mic === "transcribing"
            ? <Loader2 className="h-5 w-5 animate-spin" aria-hidden />
            : mic === "recording"
              ? <Square className="h-4 w-4" aria-hidden />
              : <Mic className="h-5 w-5" strokeWidth={1.9} aria-hidden />}
        </button>
      ) : (
        <button type="button" onClick={() => submit()} disabled={!input.trim()} aria-label={t("send")}
          data-early-send data-testid="agent-send" suppressHydrationWarning
          className="ad-btn ad-btn-primary ad-btn-icon shrink-0">
          <Send className="h-5 w-5" aria-hidden />
        </button>
      )}
    </div>
    {/* Same fixed disclaimer as the chat (audit 3.8): /dashboard is the screen
        a parent lands on, and it carried none before. */}
    <ClinicalDisclaimer className="mt-2 px-3" />
    </div>
  );
}
