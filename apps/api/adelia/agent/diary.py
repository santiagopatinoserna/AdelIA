"""Her notes read back: what she noted, day by day, and where it is going.

Owner's direction of 2026-11-21: AdelIA starts by doing one simple thing well.
She keeps everything about the baby in it from birth (what she notes, her
files, her recordings) and any question is looked up there, trends included.
Until then the notes were written and hardly read back: the record node
stores them (migration 0023), "Hoy" shows the latest one, and nothing
answered «¿cuánto ha comido hoy?». The rules left it to the classifier, the
tool loop searched only her documents, which hold none of her notes, and
«¿cuándo le di la última dosis de apiretal?» went to the guidelines by rule.

What this module keeps:

* Counting is code. Feeds per day, hours of sleep, the highest reading, grams
  a day: a miscounted feed reads as a fact to a mother at 3 a.m., so no model
  adds anything up.
* Her numbers, never a verdict. It says what she noted and when; whether that
  is normal needs sources and stays with the contract (`buscar_en_expediente`).
  The one reference it adds is the WHO percentile of each weight, length and
  head circumference, from the tables `percentil_crecimiento` already uses, at
  her corrected age when she was born before 37 weeks (and it says so).
* Not noted is not zero. A day with no feed noted is left out of the list and
  of the chart, never drawn as a day she did not eat.
* Her whole record. A weight also comes from her reports (the `observation`
  entities the extractor read), so the curve starts at birth when the
  discharge report is in, not at the first weight she typed.
* Scoped like every read (services/scope): a sibling's notes never answer. A
  report's weight is held to more than that: it must be filed under this very
  child, because a number on the wrong child's curve is worse than a gap.

Two doors: `parse_question` reads the common questions by rule and the agent
answers them with no model (agent/orchestrator._track); the
`consultar_anotaciones` tool covers the phrasings the rules do not read.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from uuid import uuid4

from adelia.agent import cards, record
from adelia.agent.pediatrics import (
    GROWTH_METRIC, growth_age, growth_percentile, percentile_label,
)
from adelia.agent.route import (
    HOW_LONG_IS_SHE,
    NOT_A_THING,
    asks_about_notes,
    names_her_reports,
    read_shorthand,
)
from adelia.clinical.red_flags import normalize
from adelia.enrichment.profile_service import UNKNOWN_PROFILE, ProfileFacts
from adelia.models import OBSERVATION_KINDS
from adelia.services.scope import Scope

#: The read tool the model calls (agent/tools.py).
TOOL = "consultar_anotaciones"
#: Every kind at once: «¿qué he anotado hoy?».
ALL = "all"
KINDS = (*OBSERVATION_KINDS, ALL)

#: How far back a question with no time in it looks. A fever is a matter of
#: days, feeds and sleep of a week, a weight curve of her whole life.
DEFAULT_DAYS: dict[str, int | None] = {
    "temperature": 3, "feed": 7, "sleep": 7, "stool": 7, "nappy": 7, "medication": 7,
    "symptom": 14, "note": 14, "vaccine": None, "weight": None, "length": None,
    "head": None, ALL: 1,
}
MAX_DAYS = 366
#: Lines of one list: a week, short enough to read with a baby in one arm.
MAX_LINES = 8
#: Rows read per kind. A year of feeds is about 3000; the newest are kept.
MAX_ROWS = 1000
#: Points of one chart: a month of days, or a weight curve from birth.
MAX_POINTS = 60


# --- the question --------------------------------------------------------------

#: The words that name each kind of note, on `normalize`d text, es/en/fr.
#: "ml" alone is not here: it is a feed unless a medicine is named.
_KIND_WORDS: dict[str, re.Pattern[str]] = {
    "feed": re.compile(
        r"\b(?:tomas?|comid[oa]|comio|comer|biberon(?:es)?|mamad[oa]|mamo|pecho|leche|"
        r"tetadas?|cucharadas?|papillas?|bebid[oa]|bebio|"
        r"feeds?|fed|eaten|ate|bottles?|milk|drank|drunk|nursed|"
        r"tetees?|biberons?|repas|mange|lait|bu)\b"),
    "sleep": re.compile(
        r"\b(?:dormid[oa]|durmio|dormir|duerme|sueno|siestas?|"
        r"slept|sleep\w*|naps?|napped|dormi|dort|sommeil|siestes?)\b"),
    "temperature": re.compile(
        r"\b(?:fiebres?|temperaturas?|febricula|fevers?|temperatures?|fievres?)\b"),
    "stool": re.compile(r"\b(?:cacas?|deposicion(?:es)?|heces|poos?|poops?|stools?|selles?)\b"),
    "nappy": re.compile(r"\b(?:panal(?:es)?|pis|nappies|nappy|diapers?|couches?)\b"),
    "weight": re.compile(
        r"\b(?:peso|pesos|pesa|pesaba|engordad[oa]|kilos?|weight|weighs?|weighed|poids|pese)\b"),
    # Only words that are her length here (review of 2026-12-15). «De media», «a
    # la altura de», «all day long», «pañales de la talla 3» and «le he medido la
    # fiebre» put a line about her centimetres in an answer about something else.
    "length": re.compile(
        r"\b(?:mide|medido|midio|crecido)\b" + NOT_A_THING + r"|"
        r"\bcuanto (?:me |le )?media\b(?! hora)|"
        r"\b(?:talla|taille)\b(?! \d)|\b(?:longitud|estatura)\b|"
        r"\b(?:su|de|(?<!\ba )la) altura\b|"
        r"\b(?:length|height|tall|grown|grandi)\b|(?<!\ba )(?<!\bsur )\bmesure\b|"
        + HOW_LONG_IS_SHE),
    # Only the whole name of the measurement: «cabeza» and «head» are where it
    # hurts and where she fell. «¿Cuántas veces se ha golpeado la cabeza esta
    # semana?» was answered «Perímetro craneal: nada anotado», with no model and
    # no source behind it (review of 2026-12-15).
    "head": re.compile(
        r"\b(?:perimetro (?:craneal|cefalico)|pc|head circumference|perimetre cranien|"
        r"tour de tete)\b"),
    "medication": re.compile(
        r"\b(?:medicin\w*|medicamento\w*|dosis|apiretal|dalsy|paracetamol|ibuprofeno|jarabe|"
        r"gotas|vitamina d|dose|doses|medicine|medication|syrup|drops|vitamin d|"
        r"doliprane|sirop|gouttes)\b"),
}
_ML = re.compile(r"\bml\b")
#: «¿Cuánto mide de perímetro craneal?» asks for the head: the verb alone does
#: not also ask for her length. A noun does («talla y perímetro craneal»).
_LENGTH_NOUN = re.compile(r"\b(?:talla|longitud|altura|estatura|length|height|taille)\b")
#: «¿Cómo va su crecimiento?»: the three measurements of a check-up.
_GROWTH = re.compile(r"\b(?:crecimiento|growth|growing|croissance)\b")
#: «¿Qué he anotado hoy?», «resumen de hoy», «mis notas»: every kind.
_EVERYTHING = re.compile(
    r"\b(?:anotado|apuntado|registrado|guardado|notas|anotaciones|apuntes|registros|resumen|"
    r"noted?|logged|log|recorded|saved|note)\b")

_LAST_N_DAYS = re.compile(r"\b(?:ultimos|last|past|derniers) (\d{1,3}) (?:dias|days|jours)\b")
_SINCE_BIRTH = re.compile(
    r"\b(?:desde que naci\w*|desde (?:el|su) nacimiento|since birth|since (?:she|he) was born|"
    r"depuis (?:la |sa )?naissance)\b")
_MONTH = re.compile(
    r"\b(?:este mes|el mes|ultimo mes|this month|last month|ce mois|le mois|dernier mois)\b")
_WEEK = re.compile(r"\b(?:semana|week|semaine)\b")
# «Antes de ayer» holds «ayer», so it is looked for first.
_TWO_DAYS_AGO = re.compile(
    r"\b(?:anteayer|antes de ayer|(?:the )?day before yesterday|avant-hier|avant hier)\b")
_YESTERDAY = re.compile(r"\b(?:ayer|yesterday|hier)\b")
#: From yesterday until now: «desde ayer», and a night, which starts on one day and
#: ends on the next («¿cuánto ha dormido esta noche?» noted at 8 is a note of today).
_SINCE_YESTERDAY = re.compile(
    r"\b(?:desde ayer|since yesterday|depuis hier|anoche|last night|cette nuit)\b")
_TODAY = re.compile(r"\b(?:hoy|today|aujourd'hui|esta manana|this morning|ce matin)\b")


@dataclass(frozen=True)
class NotesAsk:
    """Which notes, and how far back (`days` None: the kind's default)."""

    kinds: tuple[str, ...]
    days: int | None = None
    since_birth: bool = False
    #: One day of the calendar and no other, this many days back: 1 is yesterday.
    back: int | None = None
    #: Leave out the kinds with nothing noted (keeping one, so the answer is
    #: never empty): «su crecimiento» names three and she may only weigh her.
    sparse: bool = False

    def window(self, kind: str) -> int | None:
        if self.since_birth:
            return None
        if self.back is not None:
            return self.back + 1
        return self.days if self.days is not None else DEFAULT_DAYS[kind]


def parse_question(message: str) -> NotesAsk | None:
    """A question about what she noted, read by rule, or None for the model.

    The same test the route node used to send it here (route.asks_about_notes),
    so a question the rules routed is a question the rules can read. One that
    also names her reports («¿cuánto pesaba en la revisión de los 4 meses?»)
    stays with the tool loop: the answer may be in a document's text, which
    only `buscar_en_expediente` reads.
    """
    n = read_shorthand(normalize(message))
    if not asks_about_notes(n) or names_her_reports(n):
        return None
    kinds = [kind for kind, words in _KIND_WORDS.items() if words.search(n)]
    if _ML.search(n) and not {"feed", "medication"} & set(kinds):
        kinds.append("feed")
    if "head" in kinds and "length" in kinds and not _LENGTH_NOUN.search(n):
        kinds.remove("length")
    days, since_birth, back = _window(n)
    if _GROWTH.search(n) and not set(kinds) & set(GROWTH_METRIC):
        return NotesAsk((*kinds, *GROWTH_METRIC), days, since_birth, back, sparse=True)
    if not kinds:
        if not _EVERYTHING.search(n):
            return None
        kinds = [ALL]
    return NotesAsk(tuple(kinds), days, since_birth, back)


def ask_from_args(args: dict) -> NotesAsk | None:
    """The tool's arguments, checked: the model may name a kind that does not exist."""
    kind = str(args.get("kind") or ALL)
    if kind not in KINDS:
        return None
    if args.get("day") == "yesterday":
        return NotesAsk((kind,), back=1)
    days = args.get("days")
    if isinstance(days, bool) or not isinstance(days, (int, float)):
        return NotesAsk((kind,))
    return NotesAsk((kind,), max(1, min(MAX_DAYS, int(days))))


def _window(n: str) -> tuple[int | None, bool, int | None]:
    """(days back counting today, since birth, the one day back she names).

    «¿Cuánto durmió ayer?» is about yesterday. It was read as two days, so the
    answer was today and yesterday together, and when yesterday had nothing
    noted nothing said so (Santiago, 2026-12-15, question 27)."""
    if (m := _LAST_N_DAYS.search(n)) is not None:
        return max(1, min(MAX_DAYS, int(m.group(1)))), False, None
    if _SINCE_BIRTH.search(n):
        return None, True, None
    if _MONTH.search(n):
        return 30, False, None
    if _WEEK.search(n):
        return 7, False, None
    today = _TODAY.search(n) is not None
    if _TWO_DAYS_AGO.search(n):
        return (3, False, None) if today else (None, False, 2)
    if _SINCE_YESTERDAY.search(n) or (today and _YESTERDAY.search(n)):
        return 2, False, None
    if _YESTERDAY.search(n):
        return None, False, 1
    return (1 if today else None), False, None


# --- reading -------------------------------------------------------------------


@dataclass(frozen=True)
class Note:
    """One note as the summaries read it; `record`'s helpers take it as a draft."""

    kind: str
    value: float | None
    unit: str | None
    observed_at: datetime
    text: str
    #: A weight read from one of her reports, not typed by her.
    from_report: bool = False
    #: False for a day without an hour (a report's date, «al nacer»): read as the day.
    timed: bool = True


@dataclass(frozen=True)
class Reading:
    """One kind of note read back: Markdown for her (and the model), maybe a chart."""

    kind: str
    text: str
    card: dict | None = None


def window_start(days: int | None, now: datetime) -> datetime | None:
    """Local midnight `days - 1` days ago: «hoy» is since midnight, not the last 24 h."""
    if days is None:
        return None
    first = now.date() - timedelta(days=days - 1)
    return datetime.combine(first, time.min, tzinfo=now.tzinfo)


def window_end(back: int | None, now: datetime) -> datetime | None:
    """Local midnight that closes the one day she asked about, or None: until now."""
    if back is None:
        return None
    return datetime.combine(now.date() - timedelta(days=back - 1), time.min, tzinfo=now.tzinfo)


async def read_notes(
    scope: Scope, ask: NotesAsk, *, now: datetime, locale: str,
    facts: ProfileFacts = UNKNOWN_PROFILE,
) -> list[Reading]:
    """Every kind she asked about, read in one short session and summed in code."""
    from adelia.db import AsyncSessionLocal
    from adelia.services.observations import notes_since, previous_comparable

    fetched: list[tuple[str, int | None, list[Note], Note | None]] = []
    until = window_end(ask.back, now)
    # One session, no network I/O inside it (pool exhaustion once caused 500s).
    async with AsyncSessionLocal() as session:
        for kind in ask.kinds:
            days = ask.window(kind)
            since = window_start(days, now)
            rows = await notes_since(session, scope=scope, since=since, until=until,
                                     limit=MAX_ROWS, kinds=None if kind == ALL else (kind,))
            notes = [_note(row) for row in rows]
            if kind == "weight":
                reported = await _report_weights(session, scope, facts, since, now.tzinfo)
                notes = _merge(notes, [r for r in reported
                                       if until is None or r.observed_at < until], now)
            earlier = None
            if not notes and since is not None and kind != ALL:
                # Nothing yesterday: the last one she noted may be today's.
                row = await previous_comparable(
                    session, scope=scope, kind=kind,
                    before=since if until is None else now + timedelta(days=1))
                earlier = _note(row) if row is not None else None
            fetched.append((kind, days, notes, earlier))
    return _readings(fetched, ask, now=now, locale=locale, facts=facts)


def read_given(
    notes: list[Note], ask: NotesAsk, *, now: datetime, locale: str,
    facts: ProfileFacts = UNKNOWN_PROFILE,
) -> list[Reading]:
    """`read_notes` over notes already in hand: no account, no session, no query.

    The public demo's fallback (routers/demo) has an invented baby and no row
    to read: her week is a constant (demo/fixture.demo_notes). It gets the same
    windows, the same merge of a report's weight and the same sums as an
    account, so the keyless answer and the guest's answer to «¿Cuánto ha comido
    esta semana?» are the same words. A weight with `from_report` is one of her
    reports', as `_report_weights` builds them.
    """
    fetched: list[tuple[str, int | None, list[Note], Note | None]] = []
    until = window_end(ask.back, now)
    for kind in ask.kinds:
        days = ask.window(kind)
        since = window_start(days, now)
        mine = sorted((n for n in notes if kind == ALL or n.kind == kind),
                      key=lambda n: n.observed_at)
        if kind == ALL:
            mine = [n for n in mine if not n.from_report]
        inside = [n for n in mine if (since is None or n.observed_at >= since)
                  and (until is None or n.observed_at < until)]
        if kind == "weight":
            inside = _merge([n for n in inside if not n.from_report],
                            [n for n in inside if n.from_report], now)
        earlier = None
        if not inside and since is not None and kind != ALL:
            before = [n for n in mine if not n.from_report
                      and (until is not None or n.observed_at < since)]
            earlier = before[-1] if before else None
        fetched.append((kind, days, inside, earlier))
    return _readings(fetched, ask, now=now, locale=locale, facts=facts)


def _readings(
    fetched: list[tuple[str, int | None, list[Note], Note | None]], ask: NotesAsk, *,
    now: datetime, locale: str, facts: ProfileFacts,
) -> list[Reading]:
    """Each kind read, summed. A sparse ask (her growth) keeps the kinds with notes."""
    if ask.sparse and any(notes for _, _, notes, _ in fetched):
        fetched = [row for row in fetched if row[2]]
    elif ask.sparse:
        fetched = fetched[:1]
    return [summarize(kind, notes, days=days, now=now, locale=locale, facts=facts,
                      earlier=earlier, back=ask.back)
            for kind, days, notes, earlier in fetched]


def reply(readings: list[Reading]) -> str:
    return "\n\n".join(r.text for r in readings)


def _note(row) -> Note:
    return Note(row.kind, row.value, row.unit, row.observed_at, row.text,
                timed=getattr(row, "timed", True))


_WEIGHT_NAME = re.compile(r"^(?:peso|weight|poids)\b")
#: The same test as a SQL prefix, so the cap below counts weights and not every
#: value of every lab panel. `_WEIGHT_NAME` still decides, on the folded name.
_WEIGHT_PREFIXES = ("peso", "weight", "poids")
_AT_BIRTH = re.compile(r"\b(?:nacer|nacimiento|birth|naissance)\b")
_KG_UNITS = {"kg", "kgs", "kilo", "kilos", "kilogramos", "kilograms"}
_G_UNITS = {"g", "gr", "grs", "gramos", "grams", "grammes"}
#: Weights read from her reports for one curve: far more than a baby has.
MAX_REPORT_WEIGHTS = 500


async def _report_weights(session, scope: Scope, facts: ProfileFacts, since: datetime | None,
                          tz: tzinfo | None) -> list[Note]:
    """The weights her reports carry, as notes.

    A birth weight is dated at birth whatever day the report was written: a
    discharge report read at two months must not put 3,2 kg at two months.
    A value that is not a plausible baby weight in kg or g (a percentile, a
    weight-for-age ratio) is left out rather than drawn.

    Stricter than `Scope.where` on whose report it is (review of 2026-12-14).
    A scoped read also returns rows filed under no profile, which is right for
    a list of documents and wrong for a growth curve: an Apple Health or CCD
    import (always profile_id NULL) put the same weight on both siblings'
    curves, and its «Peso al nacer» was dated at each one's own birth and given
    each one's WHO percentile. With a child in the scope only her own reports
    count, plus those filed under nobody when she is the only child the account
    has ever had: there is nobody else they can be about, and without them the
    import a mother of one made lost its curve (review of 2026-12-15). A sibling
    since deleted counts as one: those rows can be hers. With no child in the
    scope (an account from before profiles) it is the whole account, as it
    always was.

    A weight from before she was born (an estimated fetal weight in the last
    ultrasound) is not hers to plot either: it opened the curve two months
    early. And the name is filtered and the rows ordered in SQL: the read used
    to take 500 `observation` entities in whatever order the table gave them
    and look for weights afterwards, so past 500 lab values the weights that
    made the curve were an accident.
    """
    import sqlalchemy as sa

    from adelia.models import Entity, Profile

    whose = scope.where(Entity)  # hers, or filed under nobody
    if scope.profile_id is not None:
        a_sibling = sa.exists().where(
            Profile.user_id == scope.user_id, Profile.relationship == "child",
            Profile.id != scope.profile_id)
        whose.append(sa.or_(Entity.profile_id == scope.profile_id, ~a_sibling))
    folded = sa.func.lower(sa.func.ltrim(Entity.name))
    rows = (await session.execute(
        sa.select(Entity.name, Entity.value, Entity.event_date)
        .where(*whose, Entity.entity_type == "observation", Entity.deleted_at.is_(None),
               sa.or_(*(folded.like(f"{prefix}%") for prefix in _WEIGHT_PREFIXES)))
        # The newest are kept, as for her notes (MAX_ROWS); the id settles ties.
        .order_by(Entity.event_date.desc().nulls_last(), Entity.id)
        .limit(MAX_REPORT_WEIGHTS)
    )).all()
    out: list[Note] = []
    for name, value, day in rows:
        n = normalize(name or "")
        if not _WEIGHT_NAME.search(n):
            continue
        kg = _kg(value)
        if kg is None:
            continue
        if _AT_BIRTH.search(n):
            day = facts.date_of_birth
        if day is None:
            continue
        if facts.date_of_birth is not None and day < facts.date_of_birth:
            continue
        if not record.plausible_weight(kg, day, facts.date_of_birth):
            continue
        at = datetime.combine(day, time(12, 0), tzinfo=tz)
        if since is not None and at < since:
            continue
        out.append(Note("weight", kg, "kg", at, name, from_report=True, timed=False))
    return out


def _kg(value) -> float | None:
    """A report's value as kilos, or None when it is not a weight we can plot.

    The unit must be there and be one of weight. It used to default to kg, so
    «Peso percentil: 15» with no unit (in range for a baby) was drawn as 15 kg.
    """
    if not isinstance(value, dict):
        return None
    raw, unit = value.get("value"), str(value.get("unit") or "").strip().lower().rstrip(".")
    try:
        number = float(str(raw).replace(",", "."))
    except (TypeError, ValueError):
        return None
    if unit in _G_UNITS:
        number /= 1000
    elif unit not in _KG_UNITS:
        return None
    low, high = record.RANGES[("weight", "kg")]
    return round(number, 3) if low <= number <= high else None


def _merge(noted: list[Note], reported: list[Note], now: datetime) -> list[Note]:
    """Her weights and her reports' in one curve; the same weight the same day once.

    Once whoever says it: her note wins over a report, and of three reports that
    repeat the birth weight (discharge, first check-up, health booklet) one
    stays. They were only compared with her notes, never with each other.
    """
    seen = {(_local_day(n, now), round(n.value or 0, 2)) for n in noted}
    extra: list[Note] = []
    for r in sorted(reported, key=lambda n: n.observed_at):
        key = (_local_day(r, now), round(r.value or 0, 2))
        if key not in seen:
            seen.add(key)
            extra.append(r)
    return sorted([*noted, *extra], key=lambda n: n.observed_at)


# --- wording ---------------------------------------------------------------------

_TITLE = {
    "es": {"feed": "Tomas", "sleep": "Sueño", "temperature": "Temperatura",
           "stool": "Deposiciones", "nappy": "Pañales mojados", "weight": "Peso",
           "length": "Talla", "head": "Perímetro craneal",
           "medication": "Medicación", "symptom": "Síntomas", "vaccine": "Vacunas",
           "note": "Notas", ALL: "Lo anotado"},
    "en": {"feed": "Feeds", "sleep": "Sleep", "temperature": "Temperature", "stool": "Stools",
           "nappy": "Wet nappies", "weight": "Weight", "length": "Length",
           "head": "Head circumference", "medication": "Medicines",
           "symptom": "Symptoms", "vaccine": "Vaccines", "note": "Notes", ALL: "What you noted"},
    "fr": {"feed": "Repas", "sleep": "Sommeil", "temperature": "Température", "stool": "Selles",
           "nappy": "Couches mouillées", "weight": "Poids", "length": "Taille",
           "head": "Périmètre crânien", "medication": "Médicaments",
           "symptom": "Symptômes", "vaccine": "Vaccins", "note": "Notes",
           ALL: "Ce que tu as noté"},
}
_TODAY_WORD = {"es": "hoy", "en": "today", "fr": "aujourd’hui"}
_YESTERDAY_WORD = {"es": "ayer", "en": "yesterday", "fr": "hier"}
_COLON = {"es": ": ", "en": ": ", "fr": "\u00a0: "}
_FEEDS = {"es": ("toma", "tomas"), "en": ("feed", "feeds"), "fr": ("repas", "repas")}
_NOTHING = {"es": "nada anotado", "en": "nothing noted", "fr": "rien de noté"}
_NOTHING_ALL = {"es": "Nada anotado", "en": "Nothing noted", "fr": "Rien de noté"}
_LAST = {"es": "Lo último: ", "en": "Last noted: ", "fr": "Dernière note\u00a0: "}
_HIGHEST = {"es": "La más alta: ", "en": "Highest: ", "fr": "La plus haute\u00a0: "}
_REPORT = {"es": " (informe)", "en": " (report)", "fr": " (compte rendu)"}
_PERCENTILE = {"es": "Percentil OMS: ", "en": "WHO percentile: ", "fr": "Percentile OMS\u00a0: "}
#: For a baby born before 37 weeks: the age the table was read at is not the one on
#: her calendar, and a mother comparing with the health booklet has to know which.
#: On each percentile and not on the line: a curve that passes the two years holds
#: both kinds, and the line said "corrected" of the ones that were not (review of
#: 2026-12-15).
_CORRECTED = {"es": " (edad corregida)", "en": " (corrected age)", "fr": " (âge corrigé)"}
_BORN_AT = {
    "es": " Nació en la semana {weeks}.",
    "en": " Born at {weeks} weeks.",
    "fr": " Naissance à {weeks} semaines d’aménorrhée.",
}
_HINT = {
    "es": "Cuéntamelo cuando pase y lo anoto.",
    "en": "Tell me when it happens and I will note it.",
    "fr": "Dis-le-moi quand ça arrive et je le note.",
}
_MORE = {"es": "- y {k} más", "en": "- and {k} more", "fr": "- et {k} de plus"}
_QUOTES = {"es": ("«", "»"), "en": ("“", "”"), "fr": ("«\u00a0", "\u00a0»")}
#: Characters that would turn her own words into Markdown (a link, an image).
_MARKDOWN = re.compile(r"([\\`*_\[\]()#<>!|~])")
#: Kinds whose meaning is in her words, not in the number.
_TOLD_IN_WORDS = {"medication", "symptom", "vaccine", "note"}


def _lang(locale: str) -> str:
    return locale if locale in _TITLE else "es"


#: The one day she asked about, by its name.
_ONE_DAY = {
    1: _YESTERDAY_WORD,
    2: {"es": "anteayer", "en": "the day before yesterday", "fr": "avant-hier"},
}


def _span(days: int | None, lang: str, back: int | None = None) -> str | None:
    if back is not None:
        return _ONE_DAY[back][lang]
    if days is None:
        return None
    if days == 1:
        return _TODAY_WORD[lang]
    if days == 2:
        return {"es": "hoy y ayer", "en": "today and yesterday", "fr": "aujourd’hui et hier"}[lang]
    return {"es": f"últimos {days} días", "en": f"last {days} days",
            "fr": f"{days} derniers jours"}[lang]


def _nothing_span(days: int | None, lang: str, back: int | None = None) -> str:
    if back is not None:
        return _ONE_DAY[back][lang]
    if days is None:
        return {"es": "todavía", "en": "yet", "fr": "pour l’instant"}[lang]
    if days == 1:
        return _TODAY_WORD[lang]
    if days == 2:
        return {"es": "hoy ni ayer", "en": "today or yesterday",
                "fr": "aujourd’hui ni hier"}[lang]
    return {"es": f"en los últimos {days} días", "en": f"in the last {days} days",
            "fr": f"ces {days} derniers jours"}[lang]


def _title(kind: str, days: int | None, lang: str, back: int | None = None) -> str:
    span = _span(days, lang, back)
    title = _TITLE[lang][kind]
    return f"{title}, {span}" if span else title


def _local_day(note: Note, now: datetime) -> date:
    return note.observed_at.astimezone(now.tzinfo).date()


def _short_date(day: date, now: datetime) -> str:
    return f"{day.day:02d}/{day.month:02d}" + ("" if day.year == now.year else f"/{day.year % 100:02d}")


def _day_word(day: date, now: datetime, lang: str) -> str:
    """«hoy», «ayer» or «18/11»: the day a list line opens with."""
    days = (now.date() - day).days
    if days == 0:
        return _TODAY_WORD[lang]
    if days == 1:
        return _YESTERDAY_WORD[lang]
    return _short_date(day, now)


def _on_day(day: date, now: datetime, lang: str) -> str:
    """«hoy», «ayer», «el 18/11»: a day inside a sentence."""
    word = _day_word(day, now, lang)
    if word in (_TODAY_WORD[lang], _YESTERDAY_WORD[lang]):
        return word
    return {"es": f"el {word}", "en": f"on {word}", "fr": f"le {word}"}[lang]


def _since(day: date, now: datetime, lang: str) -> str:
    word = _day_word(day, now, lang)
    if lang == "en":
        return f"Since {word}"
    return {"es": "Desde ", "fr": "Depuis "}[lang] + _on_day(day, now, lang)


def _plural_days(count: int, lang: str) -> str:
    one, many = {"es": ("día", "días"), "en": ("day", "days"), "fr": ("jour", "jours")}[lang]
    return f"{count} {one if count == 1 else many}"


def _quote(text: str, lang: str) -> str:
    plain = _MARKDOWN.sub(r"\\\1", " ".join((text or "").split()))[:160]
    left, right = _QUOTES[lang]
    return f"{left}{plain}{right}"


def _draft(note: Note) -> record.RecordDraft:
    return record.RecordDraft(note.kind, note.value, note.unit, note.observed_at, note.text,
                              note.timed)


def _value(note: Note, lang: str) -> str:
    return record._value_text(_draft(note), lang) or ""


def _when(note: Note, now: datetime, lang: str) -> str:
    return record._when_text(note.observed_at, now, lang, with_time=note.timed)


def _last_line(note: Note, now: datetime, lang: str) -> str:
    value = _value(note, lang) if note.unit != "count" else ""
    return f"{_LAST[lang]}{_when(note, now, lang)}{', ' + value if value else ''}."


def _trend(title: str, unit: str, style: str, points: list[dict]) -> dict | None:
    """A chart only when there is a line to draw: one point is a number, not a trend."""
    if len(points) < 2:
        return None
    return cards.card_trend(uuid4().hex[:12], title, unit, style, points[-MAX_POINTS:])


# --- the summaries ---------------------------------------------------------------


def summarize(
    kind: str, notes: list[Note], *, days: int | None, now: datetime, locale: str,
    facts: ProfileFacts = UNKNOWN_PROFILE, earlier: Note | None = None, back: int | None = None,
) -> Reading:
    """One kind of note, in her language, from oldest-first `notes`."""
    lang = _lang(locale)
    if not notes:
        return Reading(kind, _nothing(kind, days, lang, now, earlier, back))
    title = _title(kind, days, lang, back)
    if kind in ("feed", "sleep", "stool", "nappy"):
        return _daily(kind, notes, title, now, lang, one_day=back is not None)
    if kind == "temperature":
        return _temperatures(notes, title, now, lang)
    if kind in GROWTH_METRIC:
        return _growth(kind, notes, title, now, lang, facts)
    return _entries(kind, notes, title, now, lang)


def _nothing(kind: str, days: int | None, lang: str, now: datetime, earlier: Note | None,
             back: int | None = None) -> str:
    when = _nothing_span(days, lang, back)
    if kind == ALL:
        return f"{_NOTHING_ALL[lang]} {when}."
    line = f"{_TITLE[lang][kind]}{_COLON[lang]}{_NOTHING[lang]} {when}."
    if earlier is not None:
        return f"{line} {_last_line(earlier, now, lang)}"
    return f"{line} {_HINT[lang]}"


def _lines(items: list[str], lang: str) -> list[str]:
    if len(items) <= MAX_LINES:
        return items
    return [*items[:MAX_LINES], _MORE[lang].format(k=len(items) - MAX_LINES)]


def _daily(kind: str, notes: list[Note], title: str, now: datetime, lang: str,
           *, one_day: bool = False) -> Reading:
    by_day: dict[date, list[Note]] = {}
    for note in notes:
        by_day.setdefault(_local_day(note, now), []).append(note)
    unit = _chart_unit(kind, notes)
    lines: list[str] = []
    points: list[dict] = []
    for day in sorted(by_day):
        text, value = _DAY_TOTAL[kind](by_day[day], lang, unit)
        lines.append(f"- {_day_word(day, now, lang)}{_COLON[lang]}{text}")
        # None: nothing of the chart's unit that day (only minutes at the breast
        # on a chart of ml), so no bar. A zero she noted («0 cacas») is a bar:
        # it was dropped with the days that had nothing, and the chart closed
        # the gap as if the day had not been.
        if value is not None:
            points.append({"label": _short_date(day, now), "value": round(value, 2), "text": text})
    lines.reverse()
    body = [f"**{title}**", *_lines(lines, lang)]
    if not one_day:  # «Lo último» under «Tomas, ayer» is not the last she noted
        body += ["", _last_line(notes[-1], now, lang)]
    return Reading(kind, "\n".join(body), _trend(title, unit if unit != "count" else "", "bars",
                                                 points))


def _chart_unit(kind: str, notes: list[Note]) -> str:
    if kind == "feed":
        return "ml" if any(n.unit == "ml" for n in notes) else "count"
    if kind == "sleep":
        return "h"
    return "count"


def _feed_day(notes: list[Note], lang: str, unit: str) -> tuple[str, float | None]:
    """A day's feeds as text, and the day's value on the chart: None when the day
    holds nothing of the chart's unit.

    A tally she writes at night («ha hecho 3 tomas») counts feeds she may have
    noted one by one, so it was added on top of them: three bottles of 90 ml and
    that line read "6 tomas, 270 ml". The day has the larger of the two, the
    feeds noted one by one or the highest tally, and the ml are those of the
    feeds (Santiago, 2026-12-15, question 26). Two tallies of a day are the same
    count growing, not two counts. A tally of one is a feed like any other: three
    lines of «ha mamado 1 vez» are three feeds."""
    tallies = [int(n.value) for n in notes if n.unit == "count" and n.value and n.value > 1]
    count = max(len(notes) - len(tallies), *tallies, 0)
    one, many = _FEEDS[lang]
    parts = [f"{count} {one if count == 1 else many}"]
    totals = {u: sum(n.value or 0 for n in notes if n.unit == u) for u in ("ml", "min", "spoon")}
    for u, total in totals.items():
        if total:
            word = record._UNIT_WORD[lang].get(u, u)
            parts.append(f"{record._number(total, lang)} {word}")
    if unit == "ml":
        return ", ".join(parts), (totals["ml"] or None)
    return ", ".join(parts), count


def _sleep_day(notes: list[Note], lang: str, unit: str) -> tuple[str, float | None]:
    hours = sum(n.value or 0 for n in notes if n.unit == "h")
    hours += sum(n.value or 0 for n in notes if n.unit == "min") / 60
    awake = sum(n.value or 0 for n in notes if n.unit == "h_awake")
    parts = []
    if hours:
        parts.append(f"{record._number(round(hours, 1), lang)} h")
    if awake:
        parts.append(f"{record._number(awake, lang)} {record._UNIT_WORD[lang]['h_awake']}")
    # Hours awake are not hours slept: a day with only those has no sleep to draw.
    return ", ".join(parts), (round(hours, 1) or None)


def _count_day(notes: list[Note], lang: str, unit: str) -> tuple[str, float | None]:
    """Stools or wet nappies of a day. Zero is a count she noted, not an absence."""
    count = sum(n.value if n.value is not None else 1 for n in notes)
    return record._number(count, lang), count


_DAY_TOTAL = {"feed": _feed_day, "sleep": _sleep_day, "stool": _count_day, "nappy": _count_day}


def _temperatures(notes: list[Note], title: str, now: datetime, lang: str) -> Reading:
    readings = [n for n in notes if n.value is not None]
    lines = [f"- {_when(n, now, lang)}, {_value(n, lang)}" for n in reversed(readings)]
    body = [f"**{title}**", *_lines(lines, lang)]
    if len(readings) > 1:
        top = max(readings, key=lambda n: (n.value, n.observed_at))
        body += ["", f"{_HIGHEST[lang]}{_value(top, lang)}, {_when(top, now, lang)}."]
    points = [{"label": _point_label(n, now), "value": n.value, "text": _value(n, lang),
               "x": _days_after(readings[0], n)} for n in readings]
    return Reading("temperature", "\n".join(body), _trend(title, "°C", "line", points))


def _point_label(note: Note, now: datetime) -> str:
    """«21/11 07:00», or «12/11» for a day she named without an hour.

    Such a reading is stored at midday (record.MIDDAY) and the chart printed
    that as hers, «12/11 12:00», right under a text that said the day alone.
    """
    day = _short_date(_local_day(note, now), now)
    if not note.timed:
        return day
    return f"{day} {note.observed_at.astimezone(now.tzinfo):%H:%M}"


def _growth(kind: str, notes: list[Note], title: str, now: datetime, lang: str,
            facts: ProfileFacts) -> Reading:
    """A weight, a length or a head circumference over time: each measurement,
    the change since the first, and the WHO percentile then and now."""
    unit = record.GROWTH_UNITS[kind]
    weights = [n for n in notes if n.value is not None]
    lines = [f"- {_day_word(_local_day(n, now), now, lang)}{_COLON[lang]}{_value(n, lang)}"
             f"{_REPORT[lang] if n.from_report else ''}" for n in reversed(weights)]
    body = [f"**{title}**", *_lines(lines, lang)]
    first, last = weights[0], weights[-1]
    first_day, last_day = _local_day(first, now), _local_day(last, now)
    span = (last_day - first_day).days
    tail: list[str] = []
    if len(weights) > 1 and span >= 1:
        diff = (last.value or 0.0) - (first.value or 0.0)
        change = _signed(diff, record._number(abs(diff), lang))
        in_word = {"es": "en", "en": "in", "fr": "en"}[lang]
        line = (f"{_since(first_day, now, lang)}{_COLON[lang]}{change} {unit} "
                f"{in_word} {_plural_days(span, lang)}")
        if kind == "weight":
            # Grams a day is how a weight gain is talked about; a length has no
            # such everyday rate, and a made-up one would read as a norm.
            grams = _signed(diff, str(round(abs(diff) * 1000 / span)))
            per_day = {"es": "al día", "en": "a day", "fr": "par jour"}[lang]
            line += f" ({grams} g {per_day})"
        tail.append(line + ".")
    # Two weighings the same day (the health centre's scale and hers) said two
    # percentiles with the same day word, «41 hoy, 50 hoy»: one day, one
    # percentile, the later weighing's.
    percentiles = _percentiles(
        kind, [first, last] if first_day != last_day else [last], facts, now)
    # The latest weighing decides whether the line is said at all: a lone
    # percentile at birth next to today's weight would read as today's.
    if percentiles and percentiles[-1][1] == last_day:
        line = _PERCENTILE[lang] + ", ".join(
            f"{p} {_on_day(day, now, lang)}{_CORRECTED[lang] if corrected else ''}"
            for p, day, corrected in percentiles) + "."
        if any(corrected for *_, corrected in percentiles):
            line += _BORN_AT[lang].format(weeks=facts.gestational_weeks)
        tail.append(line)
    if tail:
        body += ["", *tail]
    points = [{"label": _short_date(_local_day(n, now), now), "value": n.value,
               "text": _value(n, lang), "x": _days_after(first, n)} for n in weights]
    return Reading(kind, "\n".join(body), _trend(title, unit, "line", points))


def _signed(change: float, figure: str) -> str:
    """«+0,3», «-0,1», and a bare «0». A change that rounds to nothing has no
    direction: 7,000 to 6,996 kg read «-0 kg (-0 g al día)», a minus sign that
    tells a mother her baby lost weight in front of a number that says none."""
    if figure == "0":
        return figure
    return ("+" if change >= 0 else "-") + figure


def _days_after(first: Note, note: Note) -> float:
    """Where a reading sits in time, in days: a line spaces its points by the
    calendar, so two weighings a week apart are not drawn as far apart as two
    months.

    Counted between the two instants (UTC). Python subtracts two datetimes
    that share a zone object by their wall clocks, so across Madrid's clock
    change the same two weights sat an hour apart depending on where they came
    from: a stored note arrives in UTC, a report's weight and the demo's notes
    in Madrid time. Found on 2026-12-15 by the test that holds `read_given` to
    `read_notes`.
    """
    elapsed = note.observed_at.astimezone(timezone.utc) - first.observed_at.astimezone(timezone.utc)
    return round(elapsed.total_seconds() / 86400, 3)


def _percentiles(kind: str, notes: list[Note], facts: ProfileFacts,
                 now: datetime) -> list[tuple[str, date, bool]]:
    """The WHO percentile at each measurement's age, where the table has it,
    its day, and whether it was read at a corrected age.

    At her age to the day, and «<3» or «>97» off the table's outer lines
    (agent/pediatrics, 2026-12-14): the month she had completed read a baby who
    gained 100 g in her first month as climbing from 50 to 57, and a weight
    under the lowest line as "percentil 3".

    Born before 37 weeks, at her corrected age (pediatrics.growth_age). A
    measurement from before the day she was due has no percentile here: her
    birth weight at 32 weeks is not "<3" of anything WHO measured.
    """
    if facts.date_of_birth is None or facts.sex not in ("M", "F"):
        return []
    out: list[tuple[str, date, bool]] = []
    for note in notes:
        day = _local_day(note, now)
        read_at = growth_age(facts.date_of_birth, day, facts.gestational_weeks)
        if note.value is None or read_at is None:
            continue
        p = growth_percentile(metric=GROWTH_METRIC[kind], value=note.value, sex=facts.sex,
                              age_months=read_at.months)
        if p is not None:
            out.append((percentile_label(p), day, read_at.corrected))
    return out


def _entries(kind: str, notes: list[Note], title: str, now: datetime, lang: str) -> Reading:
    """Medicines, symptoms, vaccines, notes, or everything: one line each, newest first.

    Her own words go with each of these: «2,5 ml» says nothing without the
    name of the medicine she wrote next to it.
    """
    lines = []
    for note in reversed(notes):
        if kind == ALL:
            line = record.summary(_draft(note), locale=lang, now=now)
            if note.value is None or note.kind in _TOLD_IN_WORDS:
                line += f", {_quote(note.text, lang)}"
        else:
            line = f"{_when(note, now, lang)}, {_quote(note.text, lang)}"
        lines.append(f"- {line}")
    return Reading(kind, "\n".join([f"**{title}**", *_lines(lines, lang)]))
