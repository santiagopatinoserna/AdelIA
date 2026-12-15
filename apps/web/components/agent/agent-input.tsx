"use client";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useTranslations } from "next-intl";
import { Loader2, Mic, Paperclip, Send, Square } from "lucide-react";
import { ClinicalDisclaimer } from "@/components/clinical-disclaimer";
import { useEarlyAsk } from "@/lib/early-ask";
import { Link } from "@/lib/navigation";
import { useActiveProfile } from "@/lib/profile-context";
import { UPLOAD_ACCEPT, uploadDocument } from "@/lib/upload-document";

// One field for everything (docs/specs/ADELIA_SIMPLE.md, point 3): she writes,
// dictates or attaches a file here, and has nowhere else to look for.
//
// - The clip sends a file through the upload the app already had
//   (lib/upload-document.ts), filed under the child she has open.
// - The microphone records and Voxtral transcribes (POST /agent/dictation),
//   the transcriber of the consultation recordings and the Telegram voice
//   notes. Until 2026-12-14 it was the browser's own recognition: her voice
//   went to whoever makes the browser, under a policy that named neither, and
//   Firefox had no button at all. The audio is not kept anywhere: the page
//   drops it once it is sent and the API drops it once it is transcribed. What
//   stays is the text in the field, which she reads and sends herself.
//
// Three controls, as before the clip: with the field empty the last one is the
// microphone, with text in it the send button. A fourth 44 px button cut the
// field's hint at 360 px in the three languages (e2e/usability-findings 5).

// What MediaRecorder is asked for, first supported wins (the recorder's list).
const MIME_CANDIDATES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];
// Speech, not music: half a megabyte for two minutes.
const DICTATION_BITS_PER_SECOND = 32_000;
// A dictation is a sentence or two. Past this the recording stops by itself
// and is transcribed. The API measures it too and refuses past two and a half
// (routers/agent.DICTATION_MAX_SECONDS): a consultation belongs in the
// recorder, with its consent step.
const DICTATION_MAX_MS = 120_000;

function pickMime(): string {
  return MIME_CANDIDATES.find((m) => MediaRecorder.isTypeSupported(m)) ?? "";
}

// Whether this browser can record at all. Read through useSyncExternalStore:
// false on the server and during hydration, the real answer right after, with
// no state set in an effect.
function canRecord(): boolean {
  return (
    typeof navigator !== "undefined" &&
    Boolean(navigator.mediaDevices?.getUserMedia) &&
    typeof MediaRecorder !== "undefined"
  );
}
const never = () => () => {};
const cannot = () => false;

type MicPhase = "idle" | "starting" | "recording" | "transcribing";
// One quiet line above the field, only while there is something to say.
type Note = { kind: "status" | "alert"; text: string; href?: string };

export function AgentInput({ onSubmit, onStop, disabled, placeholder }: {
  onSubmit: (text: string) => void; onStop: () => void; disabled: boolean; placeholder?: string;
}) {
  const t = useTranslations("agent");
  const tUpload = useTranslations("upload");
  const { activeId } = useActiveProfile();
  const [input, setInput] = useState("");
  const [mic, setMic] = useState<MicPhase>("idle");
  const [attaching, setAttaching] = useState(false);
  const [note, setNote] = useState<Note | null>(null);
  const micSupported = useSyncExternalStore(never, canRecord, cannot);
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const stopTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const alive = useRef(true);

  // The microphone is hers again the moment the recording ends: tracks
  // stopped, so the browser's recording light goes off before the upload.
  function release() {
    if (stopTimer.current) clearTimeout(stopTimer.current);
    stopTimer.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    recorderRef.current = null;
  }

  useEffect(() => {
    alive.current = true;
    return () => {
      // Leaving the panel mid-sentence: nothing is sent, nothing is kept.
      alive.current = false;
      const rec = recorderRef.current;
      if (rec && rec.state !== "inactive") {
        rec.onstop = null;
        rec.stop();
      }
      chunksRef.current = [];
      release();
    };
  }, []);

  async function transcribe(mime: string) {
    release();
    const audio = new Blob(chunksRef.current, { type: mime });
    chunksRef.current = [];
    if (!alive.current) return;
    if (audio.size === 0) {
      setMic("idle");
      setNote({ kind: "alert", text: t("dictationEmpty") });
      return;
    }
    setMic("transcribing");
    setNote({ kind: "status", text: t("transcribing") });
    try {
      // The audio is the body itself, through the same-origin proxy that signs
      // the request. No form, no file name: there is no file.
      const res = await fetch("/api/backend/agent/dictation", {
        method: "POST",
        headers: { "Content-Type": audio.type || "audio/webm" },
        body: audio,
      });
      if (!alive.current) return;
      // No transcriber here, or today's seconds of dictation are spent.
      if (res.status === 503 || res.status === 429) {
        setNote({ kind: "alert", text: t("dictationUnavailable") });
        return;
      }
      if (!res.ok) throw new Error(`status ${res.status}`);
      const body = (await res.json()) as { text?: unknown };
      const said = typeof body.text === "string" ? body.text.trim() : "";
      if (!alive.current) return;
      if (!said) {
        setNote({ kind: "alert", text: t("dictationEmpty") });
        return;
      }
      // After what she had already typed, never over it. It is not sent: she
      // reads what was understood and sends it, or corrects it first.
      setInput((typed) => (typed.trim() ? `${typed.trimEnd()} ${said}` : said));
      setNote(null);
    } catch {
      if (alive.current) setNote({ kind: "alert", text: t("dictationFailed") });
    } finally {
      if (alive.current) setMic("idle");
    }
  }

  async function toggleMic() {
    if (mic === "recording") {
      recorderRef.current?.stop();
      return;
    }
    if (mic !== "idle") return;
    setNote(null);
    setMic("starting");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      if (!alive.current) return;
      setMic("idle");
      setNote({ kind: "alert", text: t("dictationDenied") });
      return;
    }
    if (!alive.current) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    streamRef.current = stream;
    try {
      const mime = pickMime();
      const rec = new MediaRecorder(stream, {
        ...(mime ? { mimeType: mime } : {}),
        audioBitsPerSecond: DICTATION_BITS_PER_SECOND,
      });
      chunksRef.current = [];
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      rec.onstop = () => void transcribe(rec.mimeType || mime || "audio/webm");
      recorderRef.current = rec;
      rec.start();
      stopTimer.current = setTimeout(() => {
        if (rec.state !== "inactive") rec.stop();
      }, DICTATION_MAX_MS);
      setMic("recording");
      setNote({ kind: "status", text: t("listening") });
    } catch {
      release();
      setMic("idle");
      setNote({ kind: "alert", text: t("dictationFailed") });
    }
  }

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

  return (
    <div className="border-t border-line bg-surface p-3">
    {note && (
      <p role={note.kind === "alert" ? "alert" : "status"} data-testid="field-note"
        className={`mb-2 flex items-start gap-2 text-sm ${note.kind === "alert" ? "text-error-text" : "text-ink-soft"}`}>
        <span className="min-w-0 flex-1 break-words">{note.text}</span>
        {note.href && (
          <Link href={note.href} className="shrink-0 font-medium text-primary-text underline">
            {t("attachSee")}
          </Link>
        )}
      </p>
    )}
    {/* gap-1.5 and px-2.5, not 2 and 3: at 360 px «Demande-en plus à ce sujet»
        was cut by a few pixels (usability run, 2026-11-11). */}
    <div data-early-scope className="flex items-end gap-1.5">
      <button type="button" onClick={() => fileRef.current?.click()} disabled={attaching}
        aria-label={t("attach")} data-testid="attach-file"
        className="ad-btn ad-btn-ghost min-h-[44px] w-11 justify-center disabled:opacity-60">
        {attaching
          ? <Loader2 className="h-5 w-5 animate-spin" aria-hidden />
          : <Paperclip className="h-5 w-5" aria-hidden />}
      </button>
      <input ref={fileRef} type="file" accept={UPLOAD_ACCEPT} hidden tabIndex={-1}
        data-testid="attach-input"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) void attach(file);
          e.target.value = ""; // the same file can be chosen again after an error
        }} />
      <textarea ref={fieldRef} data-early-ask="panel" suppressHydrationWarning
        value={input} onChange={(e) => setInput(e.target.value)} rows={1}
        placeholder={placeholder ?? t("placeholder")} aria-label={t("inputLabel")}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }}
        className="ad-field max-h-32 min-h-[44px] flex-1 resize-none px-2.5 py-2" />
      {disabled ? (
        <button type="button" onClick={onStop} aria-label={t("stop")} className="ad-btn ad-btn-ghost min-h-[44px] w-11 justify-center">
          <Square className="h-5 w-5" />
        </button>
      ) : showMic ? (
        <button type="button" onClick={() => void toggleMic()} aria-pressed={mic === "recording"}
          aria-label={mic === "recording" ? t("listenStop") : t("listen")}
          disabled={mic === "starting" || mic === "transcribing"} data-testid="dictate"
          className={`ad-btn min-h-[44px] w-11 justify-center disabled:opacity-60 ${mic === "recording" ? "ad-btn-accent" : "ad-btn-ghost"}`}>
          {mic === "transcribing"
            ? <Loader2 className="h-5 w-5 animate-spin" aria-hidden />
            : mic === "recording"
              ? <Square className="h-5 w-5" aria-hidden />
              : <Mic className="h-5 w-5" aria-hidden />}
        </button>
      ) : (
        <button type="button" onClick={() => submit()} disabled={!input.trim()} aria-label={t("send")}
          data-early-send suppressHydrationWarning
          className="ad-btn ad-btn-primary min-h-[44px] w-11 justify-center">
          <Send className="h-5 w-5" />
        </button>
      )}
    </div>
    {/* Same fixed disclaimer as the chat (audit 3.8): /dashboard is the screen
        a parent lands on, and it carried none before. */}
    <ClinicalDisclaimer className="mt-2" />
    </div>
  );
}
