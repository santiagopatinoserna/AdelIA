"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useTranslations } from "next-intl";

// The one microphone of the signed-in app: the panel's field
// (components/agent/agent-input.tsx) and Modo Consulta
// (components/consulta-mode.tsx). The browser records and Voxtral transcribes
// (POST /agent/dictation), the transcriber of the consultation recordings and
// the Telegram voice notes. Until 2026-12-14 both used the browser's own
// recognition: her voice went to whoever makes the browser, under a policy that
// named neither, and Firefox had no button at all. Modo Consulta kept it one
// day more than the panel (review of 2026-12-15), which is why there is one
// hook now and not two microphones.
//
// AdelIA keeps no audio: the page drops it once it is sent and the API drops it
// once it is transcribed. What stays is the text in the field, which she reads
// and sends herself. The public demo has no account and keeps the browser's
// recognition (hooks/use-dictation.ts); the policy says so.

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

export type MicPhase = "idle" | "starting" | "recording" | "transcribing";
// One quiet line by the field, only while there is something to say.
export type MicNote = { kind: "status" | "alert"; text: string };

// What she had typed, then what was understood: after it, never over it.
export function joinDictation(typed: string, said: string): string {
  return typed.trim() ? `${typed.trimEnd()} ${said}` : said;
}

export function useVoxtralDictation({
  onText,
  onNote,
}: {
  onText: (said: string) => void;
  onNote: (note: MicNote | null) => void;
}) {
  const t = useTranslations("agent");
  const [phase, setPhase] = useState<MicPhase>("idle");
  const supported = useSyncExternalStore(never, canRecord, cannot);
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
      // Leaving the screen mid-sentence: nothing is sent, nothing is kept.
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
      setPhase("idle");
      onNote({ kind: "alert", text: t("dictationEmpty") });
      return;
    }
    setPhase("transcribing");
    onNote({ kind: "status", text: t("transcribing") });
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
        onNote({ kind: "alert", text: t("dictationUnavailable") });
        return;
      }
      if (!res.ok) throw new Error(`status ${res.status}`);
      const body = (await res.json()) as { text?: unknown };
      const said = typeof body.text === "string" ? body.text.trim() : "";
      if (!alive.current) return;
      if (!said) {
        onNote({ kind: "alert", text: t("dictationEmpty") });
        return;
      }
      // It is not sent: she reads what was understood and sends it, or
      // corrects it first.
      onText(said);
      onNote(null);
    } catch {
      if (alive.current) onNote({ kind: "alert", text: t("dictationFailed") });
    } finally {
      if (alive.current) setPhase("idle");
    }
  }

  async function toggle() {
    if (phase === "recording") {
      recorderRef.current?.stop();
      return;
    }
    if (phase !== "idle") return;
    onNote(null);
    setPhase("starting");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      if (!alive.current) return;
      setPhase("idle");
      onNote({ kind: "alert", text: t("dictationDenied") });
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
      setPhase("recording");
      onNote({ kind: "status", text: t("listening") });
    } catch {
      release();
      setPhase("idle");
      onNote({ kind: "alert", text: t("dictationFailed") });
    }
  }

  return { supported, phase, toggle };
}
