from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Values Mistral documents for `reasoning_effort` on the models in
# adelia.llm.REASONING_EFFORT_MODELS: "none" thinks minimally and returns no
# thinking trace, "high" returns a full thinking chunk before the answer and
# spends more tokens. A typo in the env var fails at boot instead of as a 422
# in the middle of a parent's chat turn.
ReasoningEffort = Literal["none", "high"]
#: The effort levels Claude takes in `output_config` for an answer. The answering
#: call always sent "medium" (services/chat_orchestrator._stream_anthropic_tokens).
AnswerEffort = Literal["low", "medium", "high"]

# The output size of every embedding model this code knows how to store, and
# the ONE place that couples a model name to a vector dimension. The `chunks`
# and `evidence_chunks` embedding columns are Vector(1024) (migrations 0001
# and 0005, models.py) because mistral-embed returns 1024 floats, so changing
# the embedding model is a migration plus a full re-embed, never a config edit:
# a model that returns another size cannot be stored, and one that returns the
# same size is still a different vector space, so every stored vector and
# every distance cut-off (evidence_max_distance) stops meaning anything.
# Settings refuses a name that is not in this table, and
# tests/test_model_config.py compares this table with the real columns, so a
# new entry cannot be added without the migration that makes it storable.
# Procedure: apps/api/docs/MODELOS.md.
EMBEDDING_MODEL_DIMENSIONS: dict[str, int] = {"mistral-embed": 1024}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_user: str = "adelia"
    postgres_password: str = "adelia_dev"
    postgres_db: str = "adelia"
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket: str = "adelia-dev"
    s3_region: str = "us-east-1"

    auth_secret: str = ""
    mistral_api_key: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    # Required when the key is not scoped to a workspace: the Console's
    # identity-backed keys linked to the whole organization are answered with a
    # 400 unless every request names the workspace (anthropic-workspace-id).
    # A wrkspc_ ID, not a secret. Empty sends no header, which is what a
    # workspace-scoped key needs.
    anthropic_workspace_id: str = ""
    agent_model: str = "claude-sonnet-5"

    # Stripe billing — 30-day free trial then a recurring subscription. Card is
    # required up front (payment_method_collection="always"); no charge during
    # the trial. Empty secret => billing disabled (endpoints return 503).
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_price_id: str = ""  # the recurring Price (e.g. 8€/mo) the trial is on
    stripe_trial_days: int = 30

    # Generation LLM. Embeddings and transcription always use Mistral: Anthropic
    # offers neither, OpenAI is wired for transcription only (stt_provider), and
    # the embeddings are a migration, not a switch (EMBEDDING_MODEL_DIMENSIONS).
    #   "mistral"    the working default, and the processor /privacidad names.
    #   "openai"     moves the RAG chat and the route classifier only.
    #   "anthropic"  moves every call Claude can serve: the RAG chat and /demo,
    #                the route classifier, entity extraction, the briefing Q&A,
    #                the consultation summary and OCR, and makes the /dashboard
    #                agent require ANTHROPIC_API_KEY instead of falling back to
    #                Mistral. It exists so the project can run on Anthropic
    #                API credit. Real families' records then leave the EU for a
    #                processor /privacidad does not name: flipping it outside
    #                dev is a legal change first (apps/api/docs/MODELOS.md 4.6).
    llm_provider: str = "mistral"  # "mistral" | "openai" | "anthropic"
    mistral_chat_model: str = "mistral-medium-latest"
    openai_chat_model: str = "gpt-5.1"
    # Read only with llm_provider="anthropic" (or demo_llm_provider="anthropic").
    # Separate settings for the same reason the Mistral ones are: pinning the
    # chat must not move extraction or the briefing with it. The routing model
    # is the small one because route() has a 2 s deadline and only picks a
    # contract; the agent keeps its own agent_model above.
    anthropic_chat_model: str = "claude-opus-5-5"
    anthropic_extraction_model: str = "claude-opus-5-5"
    anthropic_briefing_model: str = "claude-opus-5-5"
    anthropic_routing_model: str = "claude-haiku-5-5"
    # OCR on Anthropic: Claude reads the PDF or image and copies its text out
    # (workers/ocr.py). Its text feeds extraction, chunking and embeddings, so
    # this is the one model change that moves everything downstream with it.
    anthropic_ocr_model: str = "claude-opus-5-5"

    # ---- Every other model name the product sends to a provider ----
    # They used to sit inline in worker code (ocr.py, embed.py, extract.py,
    # qa_pre_baker.py), so changing one meant editing logic. The defaults below
    # are exactly the literals that were inline; tests/test_model_config.py pins
    # them, so a future bump is a visible diff in a test and not a silent edit.
    # extraction and briefing are separate settings from mistral_chat_model on
    # purpose: they share its value today, but setting MISTRAL_CHAT_MODEL for the
    # chat must never move structured extraction or the briefing with it.
    # Table of all models, what depends on each, and the approval procedure:
    # apps/api/docs/MODELOS.md.
    mistral_extraction_model: str = "mistral-medium-latest"
    mistral_briefing_model: str = "mistral-medium-latest"
    # The route node's classifier (agent/route.py): one JSON-only call that
    # only decides which contract applies, so the small model is enough and
    # keeps the 2 s deadline. Mistral (EU) for real accounts; the demo follows
    # demo_llm_provider.
    mistral_routing_model: str = "mistral-small-latest"
    mistral_ocr_model: str = "mistral-ocr-latest"
    # Not a free choice: must be a key of EMBEDDING_MODEL_DIMENSIONS (see above).
    mistral_embed_model: str = "mistral-embed"

    # Reasoning effort, per surface. None (the default, and what both were
    # before this setting existed) means the request carries no reasoning_effort
    # field at all, so it is identical to the one sent today. When set, it is sent
    # only if the configured model is on adelia.llm.REASONING_EFFORT_MODELS; on
    # any other model it is ignored with one warning, never forwarded, so it
    # cannot reach a model that would reject it. The default model name
    # "mistral-medium-latest" is NOT on that list: Mistral does not state which
    # model that alias points to, so using the knob means pinning
    # MISTRAL_CHAT_MODEL (or MISTRAL_BRIEFING_MODEL) to a listed id as a
    # deliberate second step. Neither knob has been measured; do not set them in
    # production before the evaluation in apps/api/docs/MODELOS.md.
    #   chat_reasoning_effort      read by the RAG chat stream (which also serves
    #                              /demo) and by the agent's Mistral fallback
    #   briefing_reasoning_effort  read by the briefing Q&A pre-baker
    # Not read by extraction (temperature 0, JSON) or by the consultation summary.
    chat_reasoning_effort: ReasoningEffort | None = None
    briefing_reasoning_effort: ReasoningEffort | None = None

    # How long Claude thinks before an answer of the graph (agent/graph.py), per shape.
    # The regressions replayed in production on 2026-11-11 (04:08): first word at a
    # median of 9.4 s and a p95 of 18.7 s, and the earlier battery measured 1.6 s plus
    # 8.4 ms per thinking token. Estimated that way, short answers thought about 370
    # tokens at the median (6 turns), plans about 1,480 (12) and follow-ups in a topic
    # already answered about 1,320 (11; 1,560 for the plans among them). None
    # (the default) keeps "medium", the effort every answer is sent with today, and
    # the request is byte for byte what it was. Claude only: Mistral keeps its own
    # chat_reasoning_effort. Red flags and refusals never reach a model.
    #   answer_effort_question   a short answer (intent "question")
    #   answer_effort_plan       a plan
    #   answer_effort_follow_up  a follow-up in a topic that already had an answer with
    #                            sources (agent/conversation `answered`); wins over the two
    #                            above. A correction is not a follow-up.
    # OFF until the conversation battery, run in production with and without them,
    # shows the time gained and no check lost (docs/specs/AGENT_GRAPH.md).
    answer_effort_question: AnswerEffort | None = None
    answer_effort_plan: AnswerEffort | None = None
    answer_effort_follow_up: AnswerEffort | None = None

    # ---- Dual-RAG retrieval cut-offs (cosine distance, lower = closer) ----
    # Calibrated 2026-08-31 against the production corpus (118 sources, 258
    # chunks, mistral-embed 1024d) loaded in the dev stack. Full method and
    # raw numbers: docs/CALIBRACION_UMBRAL_EVIDENCIA.md.
    #
    # Two measured populations, best-fragment distance, measured against the
    # index the code actually searches (the 110 pediatric-tagged sources; see
    # chat_orchestrator, which passes specialties=["pediatrics"]):
    #   in-corpus  (240 probes: reflujo, alimentación 6-24 m, guardería,
    #               lactancia, hierro)   p50 0.0663  p95 0.1110  max 0.1715
    #               worst case cross-topic                        max 0.1821
    #   out-of-corpus (14 probes: fibrilación auricular ESC, hipertensión,
    #               colesterol, cribado de cáncer de mama y colorrectal,
    #               endometriosis, diabetes del adulto, SBAR)
    #                                    min 0.1989  p50 0.2127  max 0.2309
    # The valley is [0.1821, 0.1989]. 0.19 keeps 240/240 in-corpus probes and
    # rejects 14/14 out-of-corpus ones.
    #
    # It was 0.20, from a first measurement whose OUT population was scored
    # against the three baby FILES (min 0.2094) while the code searched all
    # 258 chunks. Re-measured against the searched index, the nearest
    # off-corpus probe is 0.1989 (the USPSTF colorectal-screening text
    # reaching the CDC immunization schedule), so 0.20 sat 0.0011 OUTSIDE the
    # valley and leaked 1 of the 14. The previous value before that, 0.45, sat
    # above the corpus's own diameter (max pairwise distance 0.3386) and
    # filtered nothing at all: every question got four "clinical evidence"
    # fragments whether or not they were about the question.
    evidence_max_distance: float = 0.19
    # Relative cut-off, applied on top of the absolute one: a fragment is dropped
    # when its distance exceeds the BEST fragment's distance for the same query
    # by more than this margin. Measured on the public demo on 2026-10-14, the
    # absolute cut-off alone let a reflux guideline through as the fourth
    # "evidence" of a question about sudden infant death: it was inside 0.19, so
    # it passed. An absolute number says "close enough to the corpus", not
    # "close enough to what this question found", and when only one or two
    # sources are good the remaining slots get filled with the next best thing
    # the corpus has. This one is anchored to the query's own best result, so a
    # question with one good source returns one citation. Only the title of
    # that fourth card was recorded: fragment 2 of that guideline (NICE NG1) is
    # the sleeping-position advice, which IS about the question, so the card may
    # have been legitimate; the margin is aimed at its feeding fragments.
    #
    # How 0.08 was chosen, and what it was NOT checked against. There is no
    # embeddings key in the environment this was written in, so no mother's
    # question could be embedded. What was measured is the dev corpus (reflux
    # topic: 7 sources, 14 fragments used as probes, each against the other six
    # sources, the same chunk-as-query proxy docs/CALIBRACION_UMBRAL_EVIDENCIA.md
    # uses): the 2nd, 3rd and 4th best sources of the same topic sit at most
    # 0.0479, 0.0499 and 0.0557 behind the best (p90 0.0472, 0.0491, 0.0551). The
    # margin is 1.4 times the largest of them, so on that sample it removes none
    # of the sources a question legitimately has, and that is what "conservative"
    # means here: a wrongly dropped citation costs a card, a wrongly kept
    # off-topic one costs the mother's trust. It is a floor on how loose it can
    # be, not a fitted value. Short questions embed farther from a passage than a
    # passage does from another passage (the calibration doc's own caveat), so
    # the real spread may be wider; and a margin this wide does nothing when the
    # best fragment is itself poor (best 0.12 + 0.08 is already past 0.19).
    # Re-measure with `scripts/calibrate_answer_threshold.py --mode questions`
    # once a dev key exists, and read the `distance` field of the citations the
    # demo returns for the three 2026-10-14 questions. Tunable through
    # EVIDENCE_RELATIVE_MARGIN without touching code, like the absolute cut.
    evidence_relative_margin: float = 0.08
    # Patient chunks are the user's OWN documents and carry facts, not clinical
    # claims (the answer contract forbids interpreting them without an [ev_N]
    # citation), so this cut is deliberately looser: its job is to drop noise,
    # not to gate the clinical promise. Not empirically calibrated because
    # production holds 0 patient documents; re-measure once real ones exist.
    patient_max_distance: float = 0.45

    # Hybrid retrieval: pgvector cosine search cross-checked by Postgres
    # full-text search and fused by Reciprocal Rank Fusion (services/fusion.py,
    # wired in enrichment/evidence_retrieval.py and services/retrieval.py).
    #
    # OFF by default and it stays off until the eval harness says the fused
    # order is better than the vector one: a retrieval change moves what the
    # model is allowed to cite about a baby, so it is not flipped on a hunch.
    # With the flag off both retrieval functions run the exact SQL they ran
    # before it existed, and no lexical query is issued.
    #
    # The flag changes the ORDER of what survives the cut-offs above, never
    # which fragments survive: evidence_max_distance and patient_max_distance
    # remain the only admission control (see evidence_retrieval for why).
    retrieval_hybrid_enabled: bool = False

    # A mother's words rendered in the corpus's clinical Spanish (agent/lay_terms.py).
    # Measured in production on 2026-11-05: "Tiene el culito muy rojo del pañal",
    # "legañas amarillas", "granitos en las manos y en la boca" and "4 días sin
    # hacer caca" were refused while the corpus covers each topic; the fragments
    # name the condition and her sentence names what she sees
    # (docs/specs/RECUPERACION_LENGUAJE_MADRE.md). On, the retrieve step also
    # embeds her sentence plus the clinical terms the lexicon reads in it, both
    # are searched under the same cut-offs, and each fragment keeps its better
    # distance. Neither cut-off moves. OFF until scripts/eval_lay_language.py,
    # run in production, shows group A gaining and group B not moving; off,
    # retrieval makes exactly the calls it made before this setting existed.
    lay_query_expansion: bool = False

    # The baby she does not name, put back for the search (agent/implicit_subject.py).
    # Measured in prod on 2026-11-06: "Tiene 38,3 de fiebre desde esta mañana, ¿qué hago?"
    # and "Tiene diarrea desde ayer, ¿qué hago?" were refused with their sources at
    # 0.197-0.229, just past the cut, while "Mi bebé de 10 meses tiene 38,5 de fiebre"
    # found five at 0.12-0.14. On, a sentence that names nobody (no baby, no name, no
    # other person) is also searched as "Mi bebé de N meses: ..." under the same
    # cut-offs, and each fragment keeps its better distance. Neither cut-off moves. OFF
    # until scripts/eval_implicit_subject.py, run in production, shows no group B
    # question under the cut and the server golden gate passes; off, retrieval makes
    # exactly the calls it made before this setting existed.
    implicit_subject_expansion: bool = False
    # The cut-off for that second search only; her own sentence keeps
    # evidence_max_distance. Measured in prod on 2026-11-06 with
    # scripts/eval_implicit_subject.py (75 probes): every subject-less worry the
    # variant rescued matched at 0.1248-0.1631 (fever 0.1273, diarrhoea 0.1329,
    # cough 0.1371, "She won't eat" 0.1631), while the one golden B it pulled under
    # 0.19 did so at 0.1834 (B18, head lice at nursery: generic nursery-exclusion
    # fragments that never mention lice; B3 0.1953 and B2 0.2027 behind it). The
    # variant is our rewrite of her words, so it must match clearly to admit
    # anything. Never above evidence_max_distance (the lower of the two applies).
    implicit_subject_max_distance: float = 0.17

    # "Cuándo ir al médico" from the library (agent/warning_signs.py). Measured in prod on
    # 2026-11-06 (demo, Claude, 30 real questions): the croup plan cited AEP, AEPap and
    # SEUP and then said it had no evidence on when to go to the emergency room. The
    # guides say it; that paragraph was not among the four fragments retrieved. On, a
    # plan whose main search already found evidence also searches the same topic plus
    # the warning-sign words of her language, under the same two cut-offs, and adds up
    # to two new fragments. It never runs without main evidence, so it cannot turn a
    # refusal into an answer. OFF until scripts/probe_warning_signs.py, run in
    # production, shows it; off, retrieval makes exactly the calls it made before.
    warning_signs_retrieval: bool = False

    # The development warning signs, from the library (agent/development_signs.py).
    # Measured with the real model on 2026-11-11 (the conversation battery,
    # docs/BATERIA_MODELO_2026-11-11.md): «no gatea y ya tiene 10 meses» got UNICEF
    # alone and no «Cuándo ir al médico», and the guardería topic after «No es enfermo»
    # got the sick child's, while AEPap, SAP and the WHO motor study are in the corpus.
    # On, the /dashboard agent's search of a development or behaviour topic also
    # searches the topic plus the corpus's development words, under the same two
    # cut-offs, and adds up to two new fragments after the main ones. It never runs
    # without main evidence, so it cannot turn a refusal into an answer. OFF until the
    # conversation battery with the model (conversation_regressions_3.json), run in
    # production with it on, shows those sources; off, the search is the one of before.
    development_signs_retrieval: bool = False

    # A follow-up's own words, searched alone (agent/follow_up_search.py). A follow-up is
    # searched with her words in the topic, one text, and in the battery with the real
    # model of 2026-12-26 the topic outweighed what she asked now: «y si le doy zumo de
    # pera» got constipation guides, «le lavo la nariz?» fever guides, «what about
    # yogurt» cow's milk at 12 months, and the corpus has all three. On, the /dashboard
    # agent also searches her current message alone, under the same cut-offs, and adds
    # up to two new fragments after the main ones; never without main evidence. OFF
    # until conversation_regressions_5.json, run in production off and on, shows it.
    follow_up_own_search: bool = False

    # The coded refusal only for what she asked (services/answer_contract.py,
    # NO_UNASKED_REFUSALS_RULE). Same measurement: four good plans closed a section she
    # never asked for ("Cremas o pomadas", "Edad exacta en meses", "Cómo corregirla",
    # the croup warning signs) with "No tengo evidencia...". On, the contract carries one
    # more line: an unasked part without a source is left out like an empty plan
    # section. Off, the contract is byte for byte what it was.
    no_unasked_refusals: bool = False

    # A plan she can read with the baby in her arms (services/answer_contract.py,
    # PLAN_BREVITY_RULE). Measured on 29 prod plans of 2026-11-06: median 365 words,
    # up from 292 at the start of the night, with loose "Evita" paragraphs under Hoy
    # and two-sentence bullets. On, a plan's contract carries one more line that counts
    # the opening, Hoy, Vigila and No olvides and leaves "Cuándo ir al médico" uncounted;
    # short answers never get it. Off, the contract is byte for byte what it was. OFF
    # until scripts/probe_plan_brevity.py, run in production, and the golden gate show it.
    plan_brevity: bool = False

    # A follow-up in a topic already answered with sources answers what she asks now,
    # in a few cited sentences, without the plan again (services/answer_contract.py,
    # FOLLOW_UP_RULE). The same replay: median 165 words, and «y si le doy zumo de pera»
    # wrote the whole «Cuándo ir al médico» of the turn before again. «Cuándo ir al
    # médico» is written only if what is new changes it; a new warning sign always
    # goes. Off, the graph asks for the plan or the short answer as before. OFF until
    # the conversation battery, run in production, shows it.
    follow_up_brevity: bool = False

    # STT (speech-to-text). "mistral" = Voxtral (UE por defecto, diarización);
    # "openai" = whisper-1 (sin diarización). Voxtral reusa mistral_api_key.
    stt_provider: str = "mistral"  # "mistral" | "openai"
    mistral_stt_model: str = "voxtral-mini-latest"
    openai_stt_model: str = "whisper-1"
    # Default to the EU data-residency endpoint (not api.openai.com): the DPIA
    # and the /profesionales page commit to patient audio never leaving the
    # EU, and eu.api.openai.com is how we honor that for OpenAI STT. This is
    # transcription-only: openai_chat_model and the chat client are untouched,
    # so switching STT provider never moves where chat traffic goes.
    #
    # PREREQUISITE, verified live 2026-08-19: this endpoint rejects ordinary
    # projects with 401 "This endpoint is only accessible by projects with
    # geography restrictions enabled". Enabling OpenAI STT therefore needs an
    # OpenAI project with EU data residency, not just credits. Pointing this
    # at api.openai.com instead sends patient audio to the US and contradicts
    # the published privacy notice, so that swap requires a DPIA revision.
    openai_stt_base_url: str = "https://eu.api.openai.com/v1"

    # M4 ingestion surfaces
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    telegram_bot_mode: str = "webhook"  # "webhook" | "polling"
    telegram_bot_username: str = "Adelia_godiai_bot"
    # Daily diary reminder (Telegram-first daily interaction): at this local
    # hour, every linked chat without a diary entry for today gets a nudge.
    diary_reminder_hour: int = 20
    diary_reminder_tz: str = "Europe/Madrid"
    postmark_inbound_token: str = ""
    adelia_email_domain: str = "in.adelia.app"
    adelia_app_url: str = "http://localhost:3000"
    # Comma-separated browser origins allowed by CORS (web app hosts).
    cors_origins: str = "http://localhost:3000,http://localhost:3001"
    # In-process per-identity rate limiting (disable only for test suites).
    rate_limit_enabled: bool = True
    # Whose address the per-address limits count (ratelimit.client_ip). On only
    # where every public request crosses Cloudflare, which overwrites
    # CF-Connecting-IP with the real one; anywhere else a client could pick its
    # own bucket with that header, so the default is the connection's peer.
    trust_cf_connecting_ip: bool = False
    # DB connection pool — defaults too small for concurrent uploads.
    db_pool_size: int = 20
    db_max_overflow: int = 20
    db_pool_timeout: int = 30
    # Max documents processed concurrently in-process (BackgroundTasks).
    # Bounds DB-pool + Mistral-API pressure; excess uploads queue, not 500.
    # v0.2 replaces in-process tasks with a real worker queue (Celery).
    doc_processing_concurrency: int = 8
    # Reconciliation at boot (audit 4.4). A document still unprocessed this
    # many minutes after it was created was orphaned by a crash, an OOM or a
    # deploy: the in-process task died with the worker and nothing ever
    # retried it, so the app said "procesando" forever over an unrepeatable
    # recording. 15 minutes is comfortably above the slowest real pipeline
    # (a 20-minute consultation transcribes in ~2-3 min) so a healthy job in
    # flight during a restart is never requeued underneath itself.
    document_stuck_after_minutes: int = 15
    # Cap per boot so a bad night cannot start hundreds of pipelines at once;
    # the rest are picked up by the next boot or by /reprocess.
    document_requeue_limit: int = 50

    # ---- Funnel + public demo (audit 4.6, 4.7, 4.8) ----
    # Who may read the numbers: /funnel/summary, /funnel/usage,
    # /analytics/summary and the admin page. One rule (auth.admin_emails):
    # ADMIN_EMAILS, comma-separated, plus OWNER_EMAIL, the older single
    # address that a production .env may still set. Both empty by default,
    # which means nobody: the repo is public and a self-hosted install must
    # not start with someone else as its admin. Production gets Santiago's two
    # addresses from infra/docker-compose.prod.yml (decision of 2026-11-07).
    # Everyone else gets a 404, not a 403, so the endpoints do not advertise
    # that a set of numbers exists behind the right account.
    owner_email: str = ""
    admin_emails: str = ""
    # The card-free trial (audit 4.7) is granted by the code, not by Stripe:
    # an account that has never touched checkout is treated as trialing for
    # stripe_trial_days from users.created_at. Set to 0 to require checkout
    # from the first screen, as it worked until 2026-09-01.
    free_trial_days: int = 30
    # /demo is a public LLM endpoint, which is a spending endpoint anybody on
    # the internet can press. Two brakes: a per-minute rate limit per IP
    # (ratelimit.ROUTE_BUDGETS) and this hard daily ceiling, counted in the
    # funnel_counters row for "demo_ask" so it survives a restart. Past it the
    # demo answers 429 and the page says to come back tomorrow.
    demo_daily_budget: int = 300
    # Kill switch for the whole public demo (endpoints answer 503).
    demo_enabled: bool = True
    # Generation provider for the public demo ONLY ("" = follow llm_provider).
    # The demo reads one invented baby, so it can sit on a different provider
    # than the chat and briefings, which read real records and whose processor
    # (Mistral, EU) the privacy notice and the DPIA name. Moving real data to
    # another provider is a legal change; moving the demo is not.
    demo_llm_provider: str = ""  # "" | "mistral" | "openai" | "anthropic"
    # Longest question the demo will embed. A public endpoint with no cap is
    # a way to buy someone else's embeddings by the megabyte.
    demo_max_question_chars: int = 300

    @field_validator(
        "chat_reasoning_effort", "briefing_reasoning_effort", "answer_effort_question",
        "answer_effort_plan", "answer_effort_follow_up", mode="before",
    )
    @classmethod
    def _blank_effort_means_unset(cls, value):
        # An env file line such as `CHAT_REASONING_EFFORT=` arrives as "". That
        # is not a valid effort and should read as "not configured".
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("mistral_embed_model")
    @classmethod
    def _embed_model_must_have_a_known_dimension(cls, value: str) -> str:
        if value not in EMBEDDING_MODEL_DIMENSIONS:
            raise ValueError(
                f"unknown embedding model {value!r}: the vector columns are sized for "
                f"{sorted(EMBEDDING_MODEL_DIMENSIONS)}. Changing the embedding model is a "
                "migration plus a re-embed of every stored vector, not a config edit "
                "(see apps/api/docs/MODELOS.md)."
            )
        return value

    @property
    def embedding_dimension(self) -> int:
        return EMBEDDING_MODEL_DIMENSIONS[self.mistral_embed_model]

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


settings = Settings()
