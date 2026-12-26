import type { AgentThread } from "./agent-types";
// Shared endpoint definitions, parameterized by fetcher so the same surface
// works server-side (authedFetch signs with the session JWT) and browser-side
// (proxy fetch through /api/backend, which signs server-side).
// No auth import here — this module must stay bundleable for the client.

import type {
  BriefingCreate,
  BriefingDetailOut,
  BriefingOut,
} from "./briefing-types";
import type {
  ClinicalTrial,
  SavedGenomics,
  CoverageStats,
  DrugInteraction,
  GDPRTemplateContent,
  GDPRTemplateSummary,
  GuideContent,
  GuideSummary,
  IngestionImportResult,
  LabEvalBulkRequest,
  LabEvalResult,
  NormalizedCode,
  Profile,
  ProfileCreateRequest,
  VariantHit,
} from "./enrichment-types";

export type DocumentStatus = "processing" | "ready" | "failed";

export type DocumentDTO = {
  id: string;
  source: "web" | "manual" | "consulta";
  mime_type: string;
  file_name: string;
  raw_text: string | null;
  created_at: string;
  processed_at: string | null;
  status: DocumentStatus;
  entity_count: number;
  chunk_count: number;
  speaker_names?: Record<string, string> | null;
  // Post-recording essence bullets (consulta docs only, best-effort).
  summary?: string | null;
  /** Daily diary entries (Telegram): ISO date the entry is about. */
  diary_date?: string | null;
  /** GET /documents/{id}/file gives her file back. Only the single-document
   * route sets it (null in lists); false for the consultation audio. */
  original?: boolean | null;
  /** Until when a consultation's audio stays for a retry. Single-document
   * route only; null once the audio is gone and for any other document. */
  audio_until?: string | null;
};

export type TelegramLinkDTO = {
  bot_url: string;
  link_token: string;
  instructions: string;
};

export type EmailAliasDTO = {
  alias: string;
  instructions: string;
};

/** One thing of "Hoy con <nombre>" (GET /today, computed server-side). */
export type TodayItem = {
  kind: "vaccine" | "observation" | "remember";
  text: string;
  tone: "neutral" | "warn";
  /** Vaccines in `items` only: the same sentence in pieces, for a list by visit. */
  lead?: string;
  visits?: { at: string; names: string[] }[];
  close?: string | null;
};
/** `line` is the one Guardar shows, `items` the detail on /dashboard/hoy; null and
 * empty when nothing is due. */
export type TodayDTO = {
  profile_id: string | null;
  name: string | null;
  line: TodayItem | null;
  items: TodayItem[];
};

/** What a row of a document list shows (components/document-card), never its text. */
export type DocumentRow = Pick<
  DocumentDTO,
  "id" | "source" | "mime_type" | "file_name" | "created_at" | "status" | "diary_date"
>;
/** A note under its day in Historial: the confirmation card's words, her hour or none. */
export type HistoryNote = { id: string; kind: string; time: string | null; text: string };
export type HistoryDay = { day: string; notes: HistoryNote[]; documents: DocumentRow[] };
/** One child's record for a month (GET /history). `months` names the months that
 * hold something, newest first, back to the one she was born in. */
export type HistoryDTO = {
  profile_id: string | null;
  name: string | null;
  month: string | null;
  months: string[];
  days: HistoryDay[];
  /** Any document of this child, in any month. */
  has_documents: boolean;
};

/** One line of a list on Día a día: something most children do by an age. */
export type DailyMilestone = {
  id: string;
  area: "social" | "language" | "cognitive" | "movement";
  text: string;
  done: boolean;
};
/** One line of today's list. `note` is CDC's line about water under 6 months. */
export type DailyReminder = {
  id: string;
  text: string;
  repeat: "daily" | "once";
  time: string | null;
  done: boolean;
  note: string | null;
};
/** A list: `at` is "a los 4 meses"; `note` comes with the one she has reached. */
export type DailyStage = { months: number; at: string; items: DailyMilestone[]; note: string | null };
/** Día a día for one child today (GET /daily). `reason` says why there is no
 * list: no birth date, or a child past the ages the lists cover. */
export type DailyDTO = {
  profile_id: string;
  name: string | null;
  age: { text: string; months: number; corrected: string | null } | null;
  reason: "no_birth_date" | "beyond" | null;
  /** What is new today, one line each: a month turned, a list reached, the next one. */
  news: string[];
  /** What has to be done today, written by either parent (services/reminders). */
  todo: DailyReminder[];
  /** Whether a reminder with an hour reaches a phone: a Telegram chat is linked. */
  telegram: boolean;
  /** The doses not noted, in the words of Guardar's card. */
  vaccines: string | null;
  /** Every game of the age, today's first. */
  play: { id: string; text: string }[];
  tip: { id: string; text: string } | null;
  reached: DailyStage | null;
  coming: DailyStage | null;
  /** Ticked on lists the child has left behind. */
  known_before: DailyMilestone[];
  disclaimer: string | null;
  source: { name: string; url: string } | null;
};

export type Fetcher = (path: string, init?: RequestInit) => Promise<Response>;

/** Whether the baby screen still has to be shown (audit 4.3). */
export type OnboardingStatus = { needed: boolean };

export type BabyOnboarding = {
  display_name: string;
  date_of_birth?: string | null;
  sex?: "M" | "F" | "other" | null;
  /** From the discharge report, all optional (services/birth.py). The three
   *  measurements become notes dated on the day of birth, which is why the
   *  API answers 422 to one that comes without `date_of_birth`. */
  birth_weight_g?: number;
  birth_length_cm?: number;
  birth_head_cm?: number;
  gestational_weeks?: number;
};

export type BillingStatus = {
  status: string;
  active: boolean;
  plan: string | null;
  trial_end: string | null;
  current_period_end: string | null;
  trial_days: number;
  /** "stripe" | "local" | null. "local" is the card-free trial this server
   *  grants a brand-new account (audit 4.7); Stripe has never heard of it. */
  trial_source?: "stripe" | "local" | null;
  /** Whether a Stripe customer exists, i.e. whether POST /billing/portal has
   *  anything to open. Settings shows "manage" when true and "subscribe" when
   *  false, instead of a one-click button that answers 400. */
  can_manage?: boolean;
  /** A guest of the landing (2026-11-06): no card, no end date, and
   *  "Guardar mi cuenta" instead of a subscription. */
  is_guest?: boolean;
};

/** GET /analytics/summary (apps/api/adelia/services/analytics.summary). */
export type AnalyticsSummary = {
  days: number;
  from: string;
  to: string;
  totals: { visitors: number; sessions: number; pageviews: number };
  daily: { day: string; visitors: number; sessions: number; pageviews: number }[];
  funnel: {
    step: string;
    visitors: number;
    sessions: number;
    rate_from_previous: number | null;
    rate_from_first: number | null;
  }[];
  sources: {
    referrers: { domain: string | null; sessions: number; visitors: number }[];
    utm: {
      source: string | null;
      medium: string | null;
      campaign: string | null;
      content: string | null;
      sessions: number;
      visitors: number;
      steps: Record<string, number>;
      deepest: string | null;
    }[];
  };
  clicks: { path: string; element: string | null; clicks: number }[];
  recent_sessions: {
    session: string;
    started_at: string;
    last_seen_at: string;
    landing_path: string | null;
    referrer_domain: string | null;
    utm_source: string | null;
    utm_medium: string | null;
    utm_campaign: string | null;
    utm_content: string | null;
    device: string | null;
    screen_w: number | null;
    screen_h: number | null;
    locale: string | null;
    lang: string | null;
    country: string | null;
    events: {
      at: string;
      type: "pageview" | "click" | "scroll" | "step";
      path: string;
      element: string | null;
      depth: number | null;
      step: string | null;
    }[];
  }[];
  consent: { accepted: number; rejected: number; withdrawn: number };
  counters: {
    day: string;
    visit: number;
    start: number;
    signup: number;
    activation: number;
    demo_ask: number;
  }[];
  /** The /r/<code> clicks of the social networks, every code, most first. */
  links: { code: string; source: string; medium: string; content: string; clicks: number }[];
};

export function makeApi(fetcher: Fetcher) {
  return {
    /** `profileId` omitted is the default child, which is what the server render asks for. */
    async today(locale: string, profileId?: string | null): Promise<TodayDTO> {
      const q = new URLSearchParams({ locale });
      if (profileId) q.set("profile_id", profileId);
      const res = await fetcher(`/today?${q}`);
      if (!res.ok) throw new Error(`today: ${res.status}`);
      return res.json();
    },

    /** One child's record for `month` ("2026-07"); omitted, her newest month.
     * `profileId` omitted is the account's default child. */
    async history(locale: string, month?: string, profileId?: string): Promise<HistoryDTO> {
      const q = new URLSearchParams({ locale });
      if (month) q.set("month", month);
      if (profileId) q.set("profile_id", profileId);
      const res = await fetcher(`/history?${q}`);
      if (!res.ok) throw new Error(`history: ${res.status}`);
      return res.json();
    },

    /** Día a día for one child; null when the id is not a child of hers (404),
     * or the account has no child yet. */
    async daily(locale: string, profileId?: string): Promise<DailyDTO | null> {
      const q = new URLSearchParams({ locale });
      if (profileId) q.set("profile_id", profileId);
      const res = await fetcher(`/daily?${q}`);
      if (res.status === 404) return null;
      if (!res.ok) throw new Error(`daily: ${res.status}`);
      return res.json();
    },

    /** Tick or untick one line of a list for one child (POST /daily/milestones). */
    async tickMilestone(profileId: string, id: string, done: boolean, locale: string): Promise<void> {
      const res = await fetcher("/daily/milestones", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile_id: profileId, id, done, locale }),
      });
      if (!res.ok) throw new Error(`tickMilestone: ${res.status}`);
    },

    /** Write a reminder (POST /daily/reminders). Throws "red_flag" when the
     *  words are a warning sign: nothing is kept and the page says where to ask. */
    async addReminder(body: {
      profile_id: string;
      text: string;
      time: string | null;
      repeat: "daily" | "once";
      locale: string;
    }): Promise<DailyReminder> {
      const res = await fetcher("/daily/reminders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (res.status === 422) {
        const detail = ((await res.json().catch(() => ({}))) as { detail?: unknown }).detail;
        if (detail === "red_flag") throw new Error("red_flag");
      }
      if (!res.ok) throw new Error(`addReminder: ${res.status}`);
      return (await res.json()) as DailyReminder;
    },

    async tickReminder(id: string, done: boolean): Promise<void> {
      const res = await fetcher(`/daily/reminders/${id}/done`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ done }),
      });
      if (!res.ok) throw new Error(`tickReminder: ${res.status}`);
    },

    async deleteReminder(id: string): Promise<void> {
      const res = await fetcher(`/daily/reminders/${id}`, { method: "DELETE" });
      if (!res.ok) throw new Error(`deleteReminder: ${res.status}`);
    },

    /** The agent conversation she is in, or null (GET /agent/thread). */
    async agentThread(profileId?: string | null): Promise<AgentThread | null> {
      const q = new URLSearchParams();
      if (profileId) q.set("profile_id", profileId);
      const res = await fetcher(`/agent/thread?${q}`);
      if (!res.ok) throw new Error(`agentThread: ${res.status}`);
      return ((await res.json()) as { thread: AgentThread | null }).thread;
    },

    /** "Guardar mi cuenta": a claim token for the magic link (POST /guest/claim). */
    async claimGuest(email: string): Promise<string> {
      const res = await fetcher("/guest/claim", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email }),
      });
      if (!res.ok) throw new Error(`claimGuest: ${res.status}`);
      return ((await res.json()) as { token: string }).token;
    },

    /** The account the magic link signed in adopts the guest (POST /guest/adopt). */
    async adoptGuest(token: string): Promise<boolean> {
      const res = await fetcher("/guest/adopt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token }),
      });
      return res.ok;
    },

    /** Whether this account is on ADMIN_EMAILS (GET /analytics/access: 204 or 404). */
    async analyticsAccess(): Promise<boolean> {
      const res = await fetcher("/analytics/access");
      return res.status === 204;
    },

    /** The visitor analytics, admins only; null for anyone else (404). */
    async analyticsSummary(days: number): Promise<AnalyticsSummary | null> {
      const res = await fetcher(`/analytics/summary?days=${days}`);
      if (res.status === 404) return null;
      if (!res.ok) throw new Error(`analyticsSummary: ${res.status}`);
      return res.json();
    },

    async billingStatus(): Promise<BillingStatus> {
      const res = await fetcher("/billing/status");
      if (!res.ok) throw new Error(`billingStatus: ${res.status}`);
      return res.json();
    },

    onboarding: {
      async status(): Promise<OnboardingStatus> {
        const res = await fetcher("/users/me/onboarding");
        if (!res.ok) throw new Error(`onboarding.status: ${res.status}`);
        return res.json();
      },

      async complete(payload: BabyOnboarding): Promise<void> {
        const res = await fetcher("/users/me/onboarding", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (!res.ok) throw new Error(`onboarding.complete: ${res.status}`);
      },

      async skip(): Promise<void> {
        const res = await fetcher("/users/me/onboarding/skip", { method: "POST" });
        if (!res.ok && res.status !== 204) {
          throw new Error(`onboarding.skip: ${res.status}`);
        }
      },
    },

    async listDocuments(profileId?: string | null): Promise<DocumentDTO[]> {
      const qs = profileId ? `?profile_id=${encodeURIComponent(profileId)}` : "";
      const res = await fetcher(`/documents${qs}`);
      if (!res.ok) throw new Error(`listDocuments: ${res.status}`);
      return res.json();
    },

    async getDocument(id: string): Promise<DocumentDTO> {
      const res = await fetcher(`/documents/${id}`);
      if (!res.ok) throw new Error(`getDocument: ${res.status}`);
      return res.json();
    },

    /** Run the pipeline again on a document that failed or hung (audit 4.4).
     *  Returns the row reset to "processing"; the caller resumes polling. */
    async reprocessDocument(id: string): Promise<DocumentDTO> {
      const res = await fetcher(`/documents/${id}/reprocess`, { method: "POST" });
      if (!res.ok) throw new Error(`reprocessDocument: ${res.status}`);
      return res.json();
    },

    async deleteDocument(id: string): Promise<void> {
      const res = await fetcher(`/documents/${id}`, { method: "DELETE" });
      if (!res.ok) throw new Error(`deleteDocument: ${res.status}`);
    },

    async setSpeakerNames(id: string, names: Record<string, string>): Promise<DocumentDTO> {
      const res = await fetcher(`/documents/${id}/speakers`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ speaker_names: names }),
      });
      if (!res.ok) throw new Error(`setSpeakerNames: ${res.status}`);
      return res.json();
    },

    briefings: {
      async create(input: BriefingCreate): Promise<BriefingOut> {
        const res = await fetcher("/briefings", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(input),
        });
        if (!res.ok) throw new Error(`briefings.create: ${res.status}`);
        return res.json();
      },

      async list(): Promise<BriefingOut[]> {
        const res = await fetcher("/briefings");
        if (!res.ok) throw new Error(`briefings.list: ${res.status}`);
        return res.json();
      },

      async getById(id: string): Promise<BriefingDetailOut> {
        const res = await fetcher(`/briefings/${id}`);
        if (!res.ok) throw new Error(`briefings.getById: ${res.status}`);
        return res.json();
      },

      async regenerate(id: string): Promise<BriefingOut> {
        const res = await fetcher(`/briefings/${id}/regenerate`, { method: "POST" });
        if (!res.ok) throw new Error(`briefings.regenerate: ${res.status}`);
        return res.json();
      },

      async remove(id: string): Promise<void> {
        const res = await fetcher(`/briefings/${id}`, { method: "DELETE" });
        if (!res.ok) throw new Error(`briefings.remove: ${res.status}`);
      },
    },

    ingestion: {
      async listGuides(): Promise<GuideSummary[]> {
        const res = await fetcher("/ingestion/guides");
        if (!res.ok) throw new Error(`ingestion.listGuides: ${res.status}`);
        return res.json();
      },

      async getGuide(slug: string): Promise<GuideContent> {
        const res = await fetcher(`/ingestion/guides/${slug}`);
        if (!res.ok) throw new Error(`ingestion.getGuide: ${res.status}`);
        return res.json();
      },

      async listGdprTemplates(): Promise<GDPRTemplateSummary[]> {
        const res = await fetcher("/ingestion/gdpr-templates");
        if (!res.ok) throw new Error(`ingestion.listGdprTemplates: ${res.status}`);
        return res.json();
      },

      async getGdprTemplate(country: string): Promise<GDPRTemplateContent> {
        const res = await fetcher(`/ingestion/gdpr-templates/${country}`);
        if (!res.ok) throw new Error(`ingestion.getGdprTemplate: ${res.status}`);
        return res.json();
      },

      async importAppleHealth(file: File): Promise<IngestionImportResult> {
        const fd = new FormData();
        fd.append("file", file);
        const res = await fetcher("/ingestion/apple-health/import", {
          method: "POST",
          body: fd,
        });
        if (!res.ok) throw new Error(`ingestion.importAppleHealth: ${res.status}`);
        return res.json();
      },

      async importCcd(file: File): Promise<IngestionImportResult> {
        const fd = new FormData();
        fd.append("file", file);
        const res = await fetcher("/ingestion/ccd/import", {
          method: "POST",
          body: fd,
        });
        if (!res.ok) throw new Error(`ingestion.importCcd: ${res.status}`);
        return res.json();
      },

      /** `locale` travels inside the link token so the bot replies in the UI language. */
      async getTelegramLink(locale?: string): Promise<TelegramLinkDTO> {
        const qs = locale ? `?locale=${encodeURIComponent(locale)}` : "";
        const res = await fetcher(`/ingestion/telegram/link${qs}`);
        if (!res.ok) throw new Error(`ingestion.getTelegramLink: ${res.status}`);
        return res.json();
      },

      async getEmailAlias(): Promise<EmailAliasDTO> {
        const res = await fetcher("/ingestion/email/alias");
        if (!res.ok) throw new Error(`ingestion.getEmailAlias: ${res.status}`);
        return res.json();
      },
    },

    enrichment: {
      async normalize(query: string): Promise<NormalizedCode> {
        const res = await fetcher(
          `/enrichment/code-normalize?query=${encodeURIComponent(query)}`,
        );
        if (!res.ok) throw new Error(`enrichment.normalize: ${res.status}`);
        return res.json();
      },

      async evaluateLabs(payload: LabEvalBulkRequest): Promise<LabEvalResult[]> {
        const res = await fetcher("/enrichment/lab-evaluate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (!res.ok) throw new Error(`enrichment.evaluateLabs: ${res.status}`);
        return res.json();
      },

      async checkDrugInteractions(medications: string[]): Promise<DrugInteraction[]> {
        const res = await fetcher("/enrichment/drug-interactions", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ medications }),
        });
        if (!res.ok) throw new Error(`enrichment.checkDrugInteractions: ${res.status}`);
        return res.json();
      },

      async searchTrials(
        condition: string,
        country?: string,
        maxResults = 10,
      ): Promise<ClinicalTrial[]> {
        const params = new URLSearchParams({
          condition,
          max_results: String(maxResults),
        });
        if (country) params.set("country", country);
        const res = await fetcher(`/enrichment/trials?${params.toString()}`);
        if (!res.ok) throw new Error(`enrichment.searchTrials: ${res.status}`);
        return res.json();
      },

      async savedGenomics(): Promise<SavedGenomics> {
        const res = await fetcher("/enrichment/genomics");
        if (!res.ok) throw new Error(`enrichment.savedGenomics: ${res.status}`);
        return res.json();
      },

      async uploadGenomics(file: File): Promise<VariantHit[]> {
        const fd = new FormData();
        fd.append("file", file);
        const res = await fetcher("/enrichment/genomics/upload", {
          method: "POST",
          body: fd,
        });
        if (!res.ok) throw new Error(`enrichment.uploadGenomics: ${res.status}`);
        return res.json();
      },

      async listProfiles(): Promise<Profile[]> {
        const res = await fetcher("/enrichment/profiles");
        if (!res.ok) throw new Error(`enrichment.listProfiles: ${res.status}`);
        return res.json();
      },

      async createProfile(payload: ProfileCreateRequest): Promise<Profile> {
        const res = await fetcher("/enrichment/profiles", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (!res.ok) throw new Error(`enrichment.createProfile: ${res.status}`);
        return res.json();
      },

      async setDefaultProfile(id: string): Promise<Profile> {
        const res = await fetcher(`/enrichment/profiles/${id}/default`, {
          method: "POST",
        });
        if (!res.ok) throw new Error(`enrichment.setDefaultProfile: ${res.status}`);
        return res.json();
      },

      async deleteProfile(id: string): Promise<void> {
        const res = await fetcher(`/enrichment/profiles/${id}`, { method: "DELETE" });
        if (!res.ok) throw new Error(`enrichment.deleteProfile: ${res.status}`);
      },

      async coverage(): Promise<CoverageStats> {
        const res = await fetcher("/enrichment/coverage");
        if (!res.ok) throw new Error(`enrichment.coverage: ${res.status}`);
        return res.json();
      },
    },
  };
}
