# apps/api/adelia/models.py
import uuid
from datetime import datetime
from uuid import UUID as PyUUID

from sqlalchemy import (
    BigInteger, Boolean, Column, CheckConstraint, Computed, Date, DateTime, Float, ForeignKey,
    Index, Integer, LargeBinary, SmallInteger, String, Text, Time, text
)
from sqlalchemy.dialects.postgresql import UUID, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, deferred, mapped_column, relationship
from sqlalchemy.sql import expression, func
from pgvector.sqlalchemy import Vector

from adelia.db import Base


class User(Base):
    __tablename__ = "users"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String, unique=True, nullable=False, index=True)
    email_verified = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Stripe billing (30-day trial → subscription). "none" until the mom starts
    # a trial; thereafter mirrors the Stripe subscription status.
    stripe_customer_id = Column(String, nullable=True, unique=True, index=True)
    subscription_status = Column(String, nullable=False, server_default=text("'none'"))
    subscription_plan = Column(String, nullable=True)
    trial_end = Column(DateTime(timezone=True), nullable=True)
    current_period_end = Column(DateTime(timezone=True), nullable=True)

    # When the account was asked about the baby (audit 4.3). NULL = never
    # asked, which is the only condition that opens the onboarding screen;
    # a timestamp means she answered or skipped, and the answer is a
    # `child` profile.
    onboarded_at = Column(DateTime(timezone=True), nullable=True)

    # Sign-out invalidation (audit 4, "el JWT puente se sirve al navegador").
    # Every bridge token carries the version it was signed under as its `tv`
    # claim; adelia.auth.get_current_user refuses a token whose `tv` is not
    # this number. Signing out increments it, so the tokens minted for that
    # session stop being accepted the moment she leaves, instead of living
    # out their remaining minutes in whatever stole them.
    #
    # A counter rather than a deny-list: it needs no expiry sweep, no second
    # table and no cache, and it is read on the same row the request already
    # loads to prove the account exists.
    token_version = Column(Integer, nullable=False, server_default=text("0"))

    # A guest of the landing (migration 0025, decision of 2026-11-06): the demo
    # is the real app, so a visitor gets a real row, a real child (Lucía) and
    # keeps what she does. `email` then holds a synthetic `.invalid` address
    # (services/guest.py); this flag is what the code reads. It grants access
    # without a card and without an end date (auth.user_has_access), and it is
    # cleared the day she saves the account with her email.
    is_guest = Column(Boolean, nullable=False, server_default=text("false"))


class Document(Base):
    __tablename__ = "documents"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    profile_id = Column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    source = Column(String, nullable=False)
    mime_type = Column(String, nullable=False)
    s3_key = Column(String, nullable=False)
    raw_text = Column(Text)
    document_metadata = Column("metadata", JSONB)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    processed_at = Column(DateTime(timezone=True))
    deleted_at = Column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("source IN ('web','manual','consulta')", name="documents_source_check"),
        # The document list is the dashboard's first query and it is always
        # the same shape: WHERE user_id = ? AND deleted_at IS NULL ORDER BY
        # created_at DESC LIMIT ?. `ix_documents_user_id` alone made the
        # planner sort every row the account owns on every page load; with
        # created_at in the index the LIMIT is served by a backward scan, and
        # the partial predicate keeps erased rows out of the index entirely.
        Index(
            "ix_documents_user_created",
            "user_id",
            "created_at",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class Chunk(Base):
    __tablename__ = "chunks"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    profile_id = Column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    content = Column(Text, nullable=False)
    embedding = Column(Vector(1024))
    chunk_index = Column(Integer, nullable=False)
    chunk_metadata = Column("metadata", JSONB)
    # Full-text vector for hybrid retrieval (migration 0021). Generated by
    # Postgres from `content`, never written by the app, and deferred so a
    # plain entity load does not drag a vector three times the size of the text
    # across the wire. No row records its language, so the text is indexed under
    # Spanish, English and French at once; see the migration for why.
    tsv = deferred(Column(TSVECTOR, Computed(
        "to_tsvector('spanish'::regconfig, content) "
        "|| to_tsvector('english'::regconfig, content) "
        "|| to_tsvector('french'::regconfig, content)",
        persisted=True,
    )))

    __table_args__ = (
        # The chat's retrieval query (services/retrieval.py) filters chunks by
        # user_id and orders by vector distance. Until 2026-09-01 this column
        # had no index at all: the only ones on the table were the primary
        # key, the HNSW index on `embedding` and ix_chunks_document_id. With
        # `hnsw.ef_search = 40` that means the index scan stops after ~40
        # GLOBAL candidates and then throws away everyone else's rows, so past
        # a few dozen accounts a mother's own question starts coming back with
        # less of her record than exists, silently.
        Index("ix_chunks_user_id", "user_id"),
        # The lexical half of hybrid retrieval (migration 0021).
        Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),
    )


class Entity(Base):
    __tablename__ = "entities"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    profile_id = Column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    entity_type = Column(String, nullable=False)
    coding_system = Column(String)
    code = Column(String)
    name = Column(String, nullable=False)
    value = Column(JSONB)
    event_date = Column(Date)
    status = Column(String)
    provenance = Column(String, nullable=False)
    confidence = Column(Float)
    raw_quote = Column(Text)
    page = Column(Integer)
    needs_review = Column(Boolean, server_default=text("false"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    deleted_at = Column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "entity_type IN ('condition','medication','allergy','immunization',"
            "'procedure','observation','family_history','device','allergen_reaction','social_history')",
            name="entities_type_check",
        ),
        CheckConstraint(
            "provenance IN ('patient_stated','extracted_from_clinician_doc','clinician_verified')",
            name="entities_provenance_check",
        ),
        Index("ix_entities_user_type_date", "user_id", "entity_type", "status", "event_date"),
        # Scope(user_id, profile_id) reads (services/scope.py) filter on
        # user_id AND (profile_id = ? OR profile_id IS NULL), which the
        # existing index cannot serve: it leads with user_id but then jumps
        # to entity_type. This one lets the planner combine both halves of
        # the OR straight from the index, and the partial predicate matches
        # the `deleted_at IS NULL` every one of those reads carries.
        Index(
            "ix_entities_user_profile",
            "user_id",
            "profile_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class Briefing(Base):
    __tablename__ = "briefings"

    id: Mapped[PyUUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[PyUUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Which child this briefing is about. The COLUMN has existed since
    # migration 0006 (it adds profile_id to documents, entities, chunks AND
    # briefings); only the mapping was missing, so nothing could write or read
    # it and a regenerate had no way to know whose briefing it was rebuilding
    # (audit 4.1).
    profile_id: Mapped[PyUUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    target_specialty: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="processing")
    is_stale: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    html_render: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    citations: Mapped[list["BriefingCitation"]] = relationship(
        "BriefingCitation", back_populates="briefing", cascade="all, delete-orphan"
    )


class BriefingCitation(Base):
    __tablename__ = "briefing_citations"

    id: Mapped[PyUUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    briefing_id: Mapped[PyUUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("briefings.id", ondelete="CASCADE"),
        nullable=False,
    )
    entity_id: Mapped[PyUUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("entities.id", ondelete="SET NULL"),
        nullable=True,
    )
    document_id: Mapped[PyUUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    section: Mapped[str] = mapped_column(String(64), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_quote: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )

    briefing: Mapped["Briefing"] = relationship("Briefing", back_populates="citations")


class ShareLink(Base):
    __tablename__ = "share_links"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    briefing_id = Column(UUID(as_uuid=True), ForeignKey("briefings.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    token = Column(String, unique=True, nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked = Column(Boolean, server_default=text("false"))
    access_count = Column(Integer, server_default=text("0"))
    last_accessed_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class UserSettings(Base):
    __tablename__ = "user_settings"
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    llm_provider = Column(String)
    api_key_encrypted = Column(LargeBinary)
    default_share_ttl_seconds = Column(Integer, server_default=text("86400"))
    preferred_locale = Column(String, server_default=text("'es'"))


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # Which child the conversation is about: the child of its latest turn
    # (routers/chat). NULL on sessions from before 0024, which GET /today only
    # reads when the account has a single child. CASCADE, not SET NULL: see 0024.
    profile_id = Column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="CASCADE"), nullable=True
    )
    title = Column(String, nullable=False, default="Nueva conversación")
    # 'chat' (the RAG chat) or 'agent' (the /dashboard agent, stored since 0025
    # so a reload keeps the conversation and the history lists it).
    surface = Column(String(16), nullable=False, server_default=text("'chat'"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    deleted_at = Column(DateTime(timezone=True))


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id = Column(UUID(as_uuid=True), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    role = Column(String, nullable=False)  # 'user' | 'assistant'
    content = Column(Text, nullable=False)
    citations = Column(JSONB)  # list of {chunk_id, document_id, raw_quote, page}
    # The [ev_N] cards of an agent answer (0025), so a restored turn keeps its sources.
    evidence_citations = Column(JSONB)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("role IN ('user','assistant')", name="chat_messages_role_check"),
    )


# ============================================================================
# M4 ingestion surface models
# ============================================================================


class TelegramLink(Base):
    __tablename__ = "telegram_links"
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    chat_id = Column(BigInteger, nullable=False, unique=True)
    username = Column(String(64))
    linked_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # UI locale at /start time (es/en/fr): the bot replies, reminders and
    # diary headers use it. Older rows default to Spanish.
    locale = Column(String(8), nullable=False, server_default=text("'es'"), default="es")


class EmailAlias(Base):
    __tablename__ = "email_aliases"
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    alias = Column(String(128), nullable=False, unique=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class IngestionEvent(Base):
    __tablename__ = "ingestion_events"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source = Column(String(32), nullable=False)
    document_count = Column(Integer, nullable=False, server_default=text("0"))
    entity_count = Column(Integer, nullable=False, server_default=text("0"))
    error_message = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "source IN ('web', 'telegram', 'email', 'apple_health', 'ccd_import', 'gdpr_response')",
            name="ck_ingestion_events_source",
        ),
    )


# ============================================================================
# v0.2 — Dual-RAG: clinical evidence (guidelines + papers + protocols)
# ============================================================================


class EvidenceSource(Base):
    __tablename__ = "evidence_sources"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # guideline | paper | protocol | reference | experience
    source_type = Column(String(32), nullable=False)
    title = Column(String(512), nullable=False)
    organization = Column(String(128))
    publication_year = Column(Integer)
    url = Column(String(1024))
    specialties = Column(JSONB)  # list of specialty tags — stored as JSONB array for simplicity
    license = Column(String(64))
    language = Column(String(8), server_default=text("'en'"))
    # 'evidence' (studies, guidelines) or 'experience' (what other parents
    # report in public blogs and forums, migration 0022). Retrieval filters on
    # it, so a question about a baby is answered from one tier at a time and
    # an experience row can never be cited as a guideline.
    tier = Column(String(16), nullable=False, server_default=text("'evidence'"))
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "source_type IN ('guideline', 'paper', 'protocol', 'reference', 'experience')",
            name="ck_evidence_sources_type",
        ),
        CheckConstraint("tier IN ('evidence', 'experience')", name="ck_evidence_sources_tier"),
    )


class EvidenceChunk(Base):
    __tablename__ = "evidence_chunks"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id = Column(
        UUID(as_uuid=True),
        ForeignKey("evidence_sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    content = Column(Text, nullable=False)
    chunk_index = Column(Integer, nullable=False)
    chunk_metadata = Column(JSONB)
    embedding = Column(Vector(1024))
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # The owning source's language, copied here because a generated column
    # cannot read another table and `tsv` is generated from it (migration
    # 0021). The loader writes it with the chunk; tests/test_hybrid_retrieval.py
    # fails if any row disagrees with its source.
    language = Column(String(8), nullable=False, server_default=text("'en'"))
    # Full-text vector for hybrid retrieval, in the row's own language
    # (spanish / french / english, `simple` for anything else). Generated by
    # Postgres, never written by the app, deferred like Chunk.tsv.
    tsv = deferred(Column(TSVECTOR, Computed(
        "CASE language "
        "WHEN 'es' THEN to_tsvector('spanish'::regconfig, content) "
        "WHEN 'fr' THEN to_tsvector('french'::regconfig, content) "
        "WHEN 'en' THEN to_tsvector('english'::regconfig, content) "
        "ELSE to_tsvector('simple'::regconfig, content) END",
        persisted=True,
    )))

    __table_args__ = (Index("ix_evidence_chunks_tsv", "tsv", postgresql_using="gin"),)


# ============================================================================
# v0.2 — Multi-profile (familiar) support
# ============================================================================


#: Weeks of pregnancy a birth can have had (migration 0030): 22 is the edge of
#: viability, 44 is past any pregnancy carried to its end.
GESTATIONAL_WEEKS_MIN = 22
GESTATIONAL_WEEKS_MAX = 44


class Profile(Base):
    __tablename__ = "profiles"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    display_name = Column(String(128), nullable=False)
    relationship = Column(String(64), nullable=False, server_default=text("'self'"))
    date_of_birth = Column(Date)
    sex = Column(String(8))
    #: Completed weeks of pregnancy at birth (migration 0030). Under 37 the
    #: child's growth is read at her corrected age (agent/pediatrics.growth_age).
    gestational_weeks = Column(SmallInteger)
    is_default = Column(Boolean, nullable=False, server_default=text("false"))
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    deleted_at = Column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "relationship IN ('self', 'child', 'parent', 'spouse', 'sibling', 'other')",
            name="ck_profiles_relationship",
        ),
        CheckConstraint(
            "gestational_weeks IS NULL OR gestational_weeks BETWEEN "
            f"{GESTATIONAL_WEEKS_MIN} AND {GESTATIONAL_WEEKS_MAX}",
            name="ck_profiles_gestational_weeks",
        ),
    )



#: Kinds and sources of `observations` (migrations 0023, 0030 and 0032). The CHECK
#: constraints there and these tuples must match; services/observations
#: re-exports them. `length` and `head` (cm) came with 0030, and so did the
#: source `profile`: what she filled in on her child's sign-up form (the
#: measurements at birth), stored as notes of the day she was born. `milestone`
#: and the source `daily` came with 0032: something the child does now, ticked
#: on the Día a día page (services/daily).
OBSERVATION_KINDS = (
    "temperature", "feed", "sleep", "stool", "nappy", "weight", "length", "head",
    "symptom", "medication", "vaccine", "note", "milestone",
)
OBSERVATION_SOURCES = ("agent", "chat", "telegram", "profile", "daily")


class Observation(Base):
    """One fact a parent noted about her child (AGENT_GRAPH step 4)."""

    __tablename__ = "observations"
    id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_id = Column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="CASCADE"), nullable=True
    )
    kind = Column(String(24), nullable=False)
    value = Column(Float)
    unit = Column(String(16))
    text = Column(Text, nullable=False)
    observed_at = Column(DateTime(timezone=True), nullable=False)
    #: False when she named the day and not the hour (stored at midday, read as the
    #: day alone). Migration 0029. (`text` here is the column above, hence true().)
    timed = Column(Boolean, nullable=False, server_default=expression.true())
    source = Column(String(16), nullable=False)
    #: Which entry of a list this note ticks: the id of a milestone in
    #: agent/data/milestones_cdc.json («4.smiles_attention»). NULL for
    #: everything she writes in her own words. One per child (0032).
    code = Column(String(48))
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "kind IN (" + ", ".join(f"'{k}'" for k in OBSERVATION_KINDS) + ")",
            name="ck_observations_kind",
        ),
        CheckConstraint(
            "source IN (" + ", ".join(f"'{s}'" for s in OBSERVATION_SOURCES) + ")",
            name="ck_observations_source",
        ),
        Index("ix_observations_profile_kind_time", "profile_id", "kind", "observed_at"),
        Index("uq_observations_profile_code", "profile_id", "code", unique=True,
              # `text` here is the column above, as with `timed`.
              postgresql_where=expression.text("code IS NOT NULL")),
    )

#: How often a reminder comes back (migration 0033): every day, or the one day.
REMINDER_REPEATS = ("daily", "once")
#: Longest reminder: a title to read on a lock screen, not a note.
REMINDER_MAX_CHARS = 80


class Reminder(Base):
    """Something a parent wants to be reminded of for one child (migration 0033).

    Día a día, 2026-12-21: «la mamá dice que todo es su carga mental». The
    list of what has to be done today lives here instead of in one parent's
    head: either of them writes it once, and whoever opens the page sees it
    and ticks it. `done_on` and `sent_on` are days, not flags: a daily
    reminder is done today and due again tomorrow with nothing to reset.
    """

    __tablename__ = "reminders"
    id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_id = Column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    what = Column(String(REMINDER_MAX_CHARS), nullable=False)
    #: The hour it is for, in Madrid. NULL: any time today.
    at = Column(Time)
    repeat = Column(String(8), nullable=False)
    #: The day it starts: the only day of a `once`, the first of a `daily`.
    day = Column(Date, nullable=False)
    done_on = Column(Date)
    #: The last day it went out by Telegram, so it goes out once a day.
    sent_on = Column(Date)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "repeat IN (" + ", ".join(f"'{r}'" for r in REMINDER_REPEATS) + ")",
            name="ck_reminders_repeat",
        ),
        Index("ix_reminders_profile", "profile_id"),
    )


# M6 ShareLink already defined at line 145 — uses existing schema from migration 0001:
# fields: revoked (bool), access_count, last_accessed_at, expires_at, token.


class GenomicVariant(Base):
    __tablename__ = "genomic_variants"
    id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    rsid = Column(String(32), nullable=False)
    gene = Column(String(64))
    user_genotype = Column(String(8), nullable=False)
    risk_alleles = Column(JSONB, nullable=False)
    zygosity = Column(String(16), nullable=False)
    category = Column(String(32), nullable=False)
    phenotype = Column(Text, nullable=False)
    actionability = Column(Text)
    evidence_level = Column(Text)
    url = Column(String(1024))
    analyzed_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BlobTombstone(Base):
    __tablename__ = "blob_tombstones"
    s3_key = Column(String(1024), primary_key=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    not_before = Column(DateTime(timezone=True))  # NULL = delete on next sweep


CONSENT_EVENT_TYPES = ("recording_informed_professional", "recording_declined")


class ConsentEvent(Base):
    """Append-only RGPD accountability log for consultation recordings.

    Minimization by design: no doctor name, no clinic, no content — the
    professional's identity only exists (if mentioned) inside the transcript.
    Cascade-deleted with the account (art. 5.2 accountability while it lives).
    """
    __tablename__ = "consent_events"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    profile_id = Column(UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"))
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"))
    event_type = Column(String, nullable=False)
    policy_version = Column(String(64), nullable=False)
    locale = Column(String(8), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "event_type IN ('recording_informed_professional','recording_declined')",
            name="ck_consent_events_type",
        ),
    )


class FunnelCounter(Base):
    """One integer per (day, event). Counts every visitor, consenting or not.

    Since 2026-11-07 the consented journeys (AnalyticsSession, AnalyticsEvent)
    sit on top of it; this table stays the count of everyone, with nothing
    stored about anyone, and the demo's daily budget.

    Audit 4.8. /privacidad promises "no te rastreamos", so the funnel is
    measured the only way that promise allows: the server adds 1 to a counter
    and forgets everything else. There is deliberately no column for an IP, a
    user agent, a session, a user id or a referrer, and no cookie is set or
    read on the way in. Two parents and one parent twice are the same +2.

    Only pre-account events are stored ("visit", "start"): signups and
    activations are derived at read time from users.created_at and
    users.onboarded_at (services/funnel.summary), which are rows we already
    keep, so nothing is duplicated to measure them.
    """
    __tablename__ = "funnel_counters"
    day = Column(Date, primary_key=True)
    event = Column(String(32), primary_key=True)
    count = Column(BigInteger, nullable=False, server_default=text("0"))


class GuestClaim(Base):
    """"Guardar mi cuenta" in flight (migration 0025, services/guest.py).

    Only the sha256 of the token is stored: the token itself travels in the
    magic link, and whoever opens that link has proved the email, which is the
    one thing the claim needs to know.
    """

    __tablename__ = "guest_claims"
    token_hash = Column(String(64), primary_key=True)
    guest_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email = Column(String, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DemoSeedEmbedding(Base):
    """One vector per text of Lucía's seeded record, shared by every guest (0025)."""

    __tablename__ = "demo_seed_embeddings"
    content_sha256 = Column(String(64), primary_key=True)
    embedding = Column(Vector(1024), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AnalyticsConsent(Base):
    """Proof of each answer to the analytics banner (migration 0027).

    RGPD art. 7.1 asks the controller to be able to show that a visitor
    consented. The proof is the choice, the version of the text she answered
    and the date, under a random id her browser keeps with the choice, and
    nothing else: no IP, no user agent, no account. Append-only: changing
    her mind adds a row, so the latest row per `consent_id` is her current
    answer and the older ones prove what held when. Deleted by
    services.analytics.purge_expired after CONSENT_PROOF_RETENTION_DAYS.
    """

    __tablename__ = "analytics_consents"
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    consent_id = Column(UUID(as_uuid=True), nullable=False)
    choice = Column(String(12), nullable=False)
    version = Column(String(16), nullable=False)
    source = Column(String(12), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "choice IN ('accepted', 'rejected', 'withdrawn')", name="ck_analytics_consents_choice"
        ),
        Index("ix_analytics_consents_consent_created", "consent_id", "created_at"),
        Index("ix_analytics_consents_created", "created_at"),
    )


class AnalyticsSession(Base):
    """One visit of a consenting visitor (migration 0027, services/analytics).

    `visitor_id` and `session_id` are random UUIDs her browser draws after she
    accepts; neither is, nor can be joined to, a user or guest id, an email or
    an IP. What a session knows about where she came from is decided by its
    first batch and never overwritten: the referring domain (never the URL),
    the UTM parameters of the post that brought her, the device class derived
    from the user agent (which is not stored), the screen size, the language
    and, where Cloudflare says so, the country.
    """

    __tablename__ = "analytics_sessions"
    session_id = Column(UUID(as_uuid=True), primary_key=True)
    visitor_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    consent_id = Column(UUID(as_uuid=True), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=False, index=True)
    last_seen_at = Column(DateTime(timezone=True), nullable=False, index=True)
    landing_path = Column(String(160))
    referrer_domain = Column(String(100))
    utm_source = Column(String(100))
    utm_medium = Column(String(100))
    utm_campaign = Column(String(100))
    utm_content = Column(String(100))
    utm_term = Column(String(100))
    device = Column(String(8))
    screen_w = Column(Integer)
    screen_h = Column(Integer)
    lang = Column(String(16))
    locale = Column(String(5))
    country = Column(String(2))


class AnalyticsEvent(Base):
    """One step of a consenting visitor's journey (migration 0027).

    Closed vocabulary on purpose: a type, a masked path, the stable name of
    what was pressed, a scroll depth or a funnel step. There is no free text
    column, so nothing she types can be stored here even by a client bug.
    """

    __tablename__ = "analytics_events"
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey("analytics_sessions.session_id", ondelete="CASCADE"),
        nullable=False,
    )
    occurred_at = Column(DateTime(timezone=True), nullable=False, index=True)
    type = Column(String(12), nullable=False)
    path = Column(String(160), nullable=False)
    element = Column(String(80))
    depth = Column(Integer)
    step = Column(String(24))

    __table_args__ = (
        CheckConstraint(
            "type IN ('pageview', 'click', 'scroll', 'step')", name="ck_analytics_events_type"
        ),
        Index("ix_analytics_events_session_time", "session_id", "occurred_at"),
    )


class UsageCounter(Base):
    """What the AI providers cost, summed per (day, surface, operation, provider, model).

    Same promise as FunnelCounter: the labels describe the call, never the
    person. `surface` is which part of the product made it (chat, agent,
    guest, demo, ingestion, briefing, corpus, golden), `operation` is the step
    (ocr, embed, chat...). There is no column for a user, a profile, a
    document or a session, so this table can give the cost per active account
    only as a mean (services/usage.summary divides by accounts derived from
    rows we already keep), never per account. Cached input is apart from
    input, the way Anthropic bills it, so one price per column fits every
    provider (migration 0026).
    """
    __tablename__ = "usage_counters"
    day = Column(Date, primary_key=True)
    surface = Column(String(16), primary_key=True)
    operation = Column(String(32), primary_key=True)
    provider = Column(String(16), primary_key=True)
    model = Column(String(128), primary_key=True)
    calls = Column(BigInteger, nullable=False, server_default=text("0"))
    input_tokens = Column(BigInteger, nullable=False, server_default=text("0"))
    output_tokens = Column(BigInteger, nullable=False, server_default=text("0"))
    cache_read_tokens = Column(BigInteger, nullable=False, server_default=text("0"))
    cache_write_tokens = Column(BigInteger, nullable=False, server_default=text("0"))
    pages = Column(BigInteger, nullable=False, server_default=text("0"))
    audio_seconds = Column(BigInteger, nullable=False, server_default=text("0"))


class UiDismissal(Base):
    """A card or notice she closed on the panel, so it does not come back (migration 0028).

    "La barra de conectar a Telegram nunca desaparece" (2026-11-09): the
    suggestion cards are rebuilt on every request with random ids, so the only
    stable thing to remember is the kind (`key`, e.g. "link_telegram"). Kept
    per account on the server, not in the browser, so a reload or another
    phone does not bring it back. Erased with the account (ON DELETE CASCADE).
    """
    __tablename__ = "ui_dismissals"
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    key = Column(String(40), primary_key=True)
    dismissed_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
