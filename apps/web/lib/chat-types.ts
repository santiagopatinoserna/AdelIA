// Chat DTOs + SSE stream event types. No auth import — safe for client bundles.

export type Citation = {
  chunk_id: string;
  document_id: string;
  raw_quote: string;
  page: number | null;
  source_type?: "chunk" | "entity";
};

export type EvidenceCitation = {
  tag: string;
  source_id: string;
  chunk_id: string;
  title: string;
  organization?: string | null;
  year?: number | null;
  url?: string | null;
  snippet: string;
  distance?: number;
  // 'evidence' (studies, guidelines; tags ev_N) or 'experience' (what other
  // mothers report in public blogs and forums; tags ex_N). Absent means
  // evidence: older payloads and the red-flag citation never send it.
  tier?: "evidence" | "experience";
};

// What the public demo decided (apps/api/adelia/routers/demo.py `kind`).
// experience_only: no guideline or study, but the experience tier matched;
// the answer is a fixed sentence plus one "what other mothers say" section
// and its citations are all tier 'experience'.
// "tracked" (2026-12-15): the demo baby's notes read back by code, with their
// trend cards (agent/diary on the API). No model wrote it and it cites nothing.
export type DemoAnswerKind =
  | "answer" | "red_flag" | "no_evidence" | "evidence_only" | "experience_only" | "clarify"
  | "tracked";

// kind "clarify" (AGENT_GRAPH step 3): one question, two or three values as
// buttons and a way out. The labels come from the API in her language; the
// page sends the pressed value back as `clarification` with the same question.
export type DemoClarifyOption = { value: string; label: string };
export type DemoClarify = {
  field: "age" | "temperature";
  question: string;
  options: DemoClarifyOption[];
  skip: DemoClarifyOption;
};

// What the route node decided (apps/api/adelia/agent/graph.py, AGENT_GRAPH
// step 2). "question" is answered with one sentence and a few cited bullets
// and is titled as an answer; anything else, or nothing (a red flag, an
// older API), keeps the plan's wording.
export type DemoIntent = "plan" | "question" | "record" | "track" | "clarify" | "other";

export type ChatMessage = {
  id: string;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  evidence_citations?: EvidenceCitation[];
  created_at: string;
};

export type ChatSession = {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
};

export type ChatSessionDetail = ChatSession & {
  messages: ChatMessage[];
};

export type StreamEvent =
  | { type: "start"; session_id: string }
  | { type: "token"; content: string }
  | {
      type: "final";
      session_id: string;
      citations: Citation[];
      evidence_citations: EvidenceCitation[];
    }
  | { type: "error"; content: string };

export function* parseBufferBlocks(
  read: () => string,
  write: (rest: string) => void,
): Generator<StreamEvent> {
  // SSE servers (sse-starlette) separate events with CRLF CRLF; normalize so
  // the split works whether the separator is \n\n or \r\n\r\n. Without this,
  // tokens arrive but never parse — the chat answer never renders.
  let buffer = read().replace(/\r\n/g, "\n");
  let blockEnd: number;
  while ((blockEnd = buffer.indexOf("\n\n")) !== -1) {
    const rawBlock = buffer.slice(0, blockEnd);
    buffer = buffer.slice(blockEnd + 2);
    const block = rawBlock.trim();
    if (!block) continue;

    let eventType = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) eventType = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
    }
    if (dataLines.length === 0) continue;
    let payload: Record<string, unknown>;
    try {
      payload = JSON.parse(dataLines.join("\n"));
    } catch (e) {
      // SSE protocol issue or partial JSON — log + skip rather than
      // silently dropping diagnostic info.
      if (typeof console !== "undefined") {
        console.warn("[chat-client] SSE parse error", rawBlock, e);
      }
      continue;
    }

    if (eventType === "start") {
      yield { type: "start", session_id: String(payload.session_id ?? "") };
    } else if (eventType === "token") {
      yield { type: "token", content: String(payload.content ?? "") };
    } else if (eventType === "final") {
      yield {
        type: "final",
        session_id: String(payload.session_id ?? ""),
        citations: (payload.citations as Citation[]) ?? [],
        evidence_citations: (payload.evidence_citations as EvidenceCitation[]) ?? [],
      };
    } else if (eventType === "error") {
      yield { type: "error", content: String(payload.content ?? "unknown error") };
    }
  }
  write(buffer);
}
