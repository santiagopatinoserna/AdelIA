"""The `record` node's logic: read a diary line, guard it, confirm it, write it.

AGENT_GRAPH build step 4. A mother writes "hoy ha tenido 37,8 a las 5 de la
tarde" to leave it noted, not to get a plan. The graph routes that to
`record` (only with an account) and this module turns it into one
observation (migration 0023):

1. Extraction. Rules first: free, deterministic, and the only layer that
   worked in production on 2026-10-23, when the small Mistral model answered
   429 to every call. They read every `record` line of the routing set. The
   model (strict JSON, same provider choice as the route node) fills what
   the rules cannot, and is validated against plausible ranges; a line
   nobody can read is still kept, as a note.
2. Guard on the VALUE (principle 1). The message already went through
   `clinical/red_flags`, but a value the model read from words ("treinta y
   ocho dos") did not, so the reading is checked again on its own.
3. A confirmation card with the entry exactly as it will be saved
   (principle 3). What comes back from the browser on confirm is validated
   again: the browser is not trusted.
4. One line back, with the previous comparable reading when there is one:
   "Anotado: 37,8 °C, hoy a las 16:10. La anterior: ayer, 37,2 °C."

The day she names (2026-11-24). AdelIA keeps everything from birth
(docs/specs/ADELIA_SIMPLE.md), and until then only "hoy", "ayer" and a clock
were read: «al nacer pesó 3,2 kg» went in as today's weight, a fall of four
kilos on her curve, and the card refused anything older than a week. The rules
now read the day in the line (at birth, at N months, N weeks ago, 12 October,
12/10), the floor is the day she was born, and a day this record cannot hold
(before the birth, not yet come) keeps her words as a note with no number:
a number at the wrong date is worse than none.
"""
from __future__ import annotations

import calendar
import json
import logging
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Awaitable, Callable
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from adelia.agent import cards
from adelia.agent.pediatrics import PRETERM_BEFORE_WEEKS, TERM_WEEKS
from adelia.clinical import red_flags
from adelia.clinical.red_flags import normalize, temperature_in
from adelia.models import OBSERVATION_KINDS
from adelia.services import usage

logger = logging.getLogger(__name__)

#: The write tool the confirmation card carries (agent canvas -> card_action).
RECORD_TOOL = "registrar_observacion"

#: The kinds a line she writes can become. `milestone` is not one: it is ticked
#: on the Día a día page against a list (services/daily), with the line's id.
#: Offering it to the model would change a prompt nobody has measured since,
#: and «ya gatea» written here stays the note it was before.
WRITTEN_KINDS = tuple(kind for kind in OBSERVATION_KINDS if kind != "milestone")

#: (kind, unit) -> plausible range. A value outside it is not stored as that
#: kind: a typo, a misread unit or a model that invented a number.
RANGES: dict[tuple[str, str], tuple[float, float]] = {
    ("temperature", "°C"): (34.0, 43.0),
    ("feed", "ml"): (1, 400),
    ("feed", "min"): (1, 120),
    ("feed", "count"): (1, 20),
    ("feed", "spoon"): (1, 30),
    ("sleep", "h"): (0.1, 24),
    ("sleep", "min"): (1, 600),
    ("sleep", "h_awake"): (0.1, 12),
    ("stool", "count"): (0, 20),
    ("nappy", "count"): (0, 30),
    # From 0.3 kg, not 1.5: a baby born at 24 weeks weighs about 0.6 kg, and her
    # birth weight is the first line of her record (migration 0030). Below 1.5
    # only in her first weeks: see `plausible_weight`.
    ("weight", "kg"): (0.3, 30),
    ("length", "cm"): (20, 130),
    ("head", "cm"): (15, 60),
    ("medication", "ml"): (0.1, 30),
    ("medication", "mg"): (1, 2000),
    ("symptom", "count"): (0, 50),
}
#: A weight under this is a preterm baby in her first weeks, or it is not her
#: weight: «se ha comido 0,5 kg de fruta» put 0,5 kg on the curve of a child of
#: seven months (review of 2026-12-15). Two months from birth, and for one born
#: before 37 weeks two months from the day she was due: a baby of 28 weeks may
#: still be under it when the calendar says three months, and her unit weighs her
#: every day (question 43). Nobody that age eats half a kilo of anything.
SMALL_WEIGHT_KG = 1.5
SMALL_WEIGHT_AGE = timedelta(days=60)
#: Kinds that may be stored with no value at all.
VALUELESS = {"symptom", "medication", "vaccine", "note"}
#: What a check-up measures, and the unit each is stored in. One line may hold
#: the three («pesa 7,2 kg, mide 68 cm y 43 de perímetro craneal») and one card
#: notes them together (`RecordDraft.also`).
GROWTH_UNITS = {"weight": "kg", "length": "cm", "head": "cm"}
#: How far back a note may be dated when the profile has no date of birth (with
#: one, the floor is the day she was born), and how far ahead (clock skew).
MAX_AGE = timedelta(days=7)
MAX_AHEAD = timedelta(minutes=15)
MAX_TEXT = 500
#: A day named without an hour is stored at midday, away from both midnights, so
#: no time zone moves it to another day. It reads as the day alone (`timed`).
MIDDAY = time(12, 0)


@dataclass(frozen=True)
class RecordDraft:
    kind: str
    value: float | None
    unit: str | None
    observed_at: datetime
    text: str
    #: False when she named the day but not the hour (migration 0029).
    timed: bool = True
    #: The other growth measurements of the same line, each (kind, value, unit),
    #: noted with this one at the same moment. Only next to a growth kind.
    also: tuple[tuple[str, float, str], ...] = ()


# --- extraction: rules ---------------------------------------------------------

_NUM = r"(\d{1,4}(?:[.,]\d{1,3})?)"


def _num(raw: str) -> float:
    return float(raw.replace(",", "."))


_MEDICATION = re.compile(
    r"\b(?:le he dado|le di|le hemos dado|le ha dado|le han dado|gave (?:her|him|it)|"
    r"(?:je )?lui ai donne|on lui a donne)\b.*?" + _NUM + r"\s*(ml|mg)\b"
)
_WEIGHT_KG = re.compile(_NUM + r"\s*(?:kg|kilos?)\b")
# Grams, as a discharge report writes a birth weight: «3250 g», «3.250 g». Read
# as a weight only next to a word that says so (`_WEIGHS`): «ha comido 120 g de
# puré» is a meal.
_WEIGHT_G = re.compile(r"(?<![\d.,])(\d{3,4}|\d[.,]\d{3})\s*(?:g|gr|grs|gramos?|grams?|grammes?)\b")
_WEIGHS = re.compile(r"\b(?:pes\w+|weigh\w*|poids)\b")
# What she gained or lost is not what she weighs: «ha engordado 300 g» as a weight
# was 0,3 kg on the curve, and so was «ha bajado 300 g de peso» (review of
# 2026-12-15). The verb right before the number, «de peso» in between at most;
# «ha subido a 7 kg» and «ha bajado a 3,2 kg» are weights (the "a" is not
# allowed here), and «peso bajo 2,3 kg» is an adjective.
_CHANGE_VERB = (r"\b(?:engord\w+|ganado|gano|cogido|cogio|aument\w+|subido|subio|gained|put on|"
                r"a pris|pris|grossi|"
                r"perd\w+|pierd\w+|bajado|baja|(?<!peso )bajo|adelgaz\w+|lost|loses|losing|"
                r"maigri)\s+(?:(?:de )?peso:?\s+|weight:?\s+|(?:du )?poids\s*:?\s+)?"
                r"(?:ya\s+)?(?:de\s+|unos\s+|casi\s+|about\s+|almost\s+|environ\s+)?")
_CHANGED = re.compile(_CHANGE_VERB + "$")
_CHANGED_ANYWHERE = re.compile(_CHANGE_VERB + r"\d")
_CM_VALUE = re.compile(_NUM + r"\s*(?:cm|centimetros?|centimetres?|centimeters?)\b")
# Which measurement a number of centimetres is: by the words around it, never
# by its size (a 43 cm head and a 43 cm preterm baby are both real). The name
# before it with no other number in between, or right after it («43 cm de
# perímetro»). A bare «68 cm» with neither is left to the model or kept as her
# words.
_HEAD_BEFORE = re.compile(
    r"\b(?:perimetro(?: craneal| cefalico| de (?:la )?cabeza)?|pc|cabeza|"
    r"head(?: circumference)?|perimetre (?:cranien|cephalique)|tour de tete)\b[^\d]{0,24}$")
_LENGTH_NOUN_BEFORE = re.compile(
    r"\b(?:talla|longitud|altura|estatura|length|height|taille)\b[^\d]{0,24}$")
_LENGTH_VERB_BEFORE = re.compile(
    r"\b(?:mide|midio|media|medido|measures?|measured|mesure|mesurait)\b[^\d]{0,24}$")
_HEAD_AFTER = re.compile(
    r"^\s*(?:de (?:perimetro|cabeza|pc)\b|head\b|(?:de )?tour de tete\b|de perimetre\b)")
_LENGTH_AFTER = re.compile(
    r"^\s*(?:de (?:talla|largo|longitud|altura|estatura)\b|long\b|tall\b|de long\b)")
# The head by its full name needs no unit: «perímetro craneal 43», «PC: 43,5».
# «Talla 68» does: without its cm it is a size of clothes.
_HEAD_BARE = re.compile(
    r"\b(?:perimetro (?:craneal|cefalico)|pc|head circumference|"
    r"perimetre (?:cranien|cephalique)|tour de tete)\b\s*(?:de\s+|es\s+|is\s+|of\s+|est\s+)?[:=]?\s*" + _NUM +
    r"(?![.,]?\d)(?!\s*(?:kg|kilos?|g|gr|ml|mg|mes|month|mois|semana|week|semaine|dia|day|"
    r"jour|%|cm|centim))")
# And the other way round, as she says it after the weight and the length: «y 43
# de perímetro craneal».
_HEAD_BARE_AFTER = re.compile(
    _NUM + r"\s+(?:de|of) (?:perimetro (?:craneal|cefalico)|pc|head circumference|"
    r"perimetre (?:cranien|cephalique)|tour de tete)\b")
_FEED_ML = re.compile(_NUM + r"\s*(?:ml|cc|mililitros?)\b")
_SLEEP_VERB = re.compile(r"\b(?:dormid\w*|duerme|siestas?|slept|sleep|naps?|napped|dormi|dort|sieste)\b")
_AWAKE = re.compile(r"\b(?:despiert\w*|awake|eveille\w*|reveille\w*)\b")
_HOURS = re.compile(_NUM + r"\s*(?:h|horas?|hours?|hrs?|heures?)\b")
_MINUTES = re.compile(_NUM + r"\s*(?:min|minutos?|minutes?)\b")
_STOOL = re.compile(r"(\d{1,2})\s*(?:cacas?|deposiciones|poops?|stools?|selles)\b")
_NAPPY = re.compile(r"(\d{1,2})\s*(?:panales|pañales|nappies|diapers|couches)\b")
_FEED_WORD = re.compile(r"\b(?:mamado|mamar|tomas?|biberon(?:es)?|bottles?|feeds?|fed|tetee?s?|biberons?)\b")
_TIMES = re.compile(r"(\d{1,2})\s*(?:veces|vez|times|fois|tomas|biberones|bottles|feeds)\b")
_VOMIT = re.compile(r"\b(?:vomitado|vomita|vomited|threw up|vomi)\b")
_SPOONS = re.compile(r"(\d{1,2})\s*(?:cucharadas?|cucharaditas?|spoons?|spoonfuls?|cuilleres?)\b")

# Time of day: "a las 5 de la tarde", "a las 22", "at 4 pm", "a 16h".
# A bare "a <n>" is an hour only with its "h" or its minutes («à 16h», «a 16:30»)
# and never the end of a range («de 3 a 4 h»): «ha subido a 7 kg» was stored at
# 07:00 and «de 3 a 4 biberones» at 04:00 (review of the stack, 2026-12-14). And
# no hour is followed by a decimal or a unit of its own: "she is at 7.5 kg" is a
# weight.
_CLOCK = re.compile(
    r"\b(?:a las|a la|at|(?<!de \d )(?<!de \d\d )a(?=\s+\d{1,2}(?::\d{2}|\s*h(?:\s*\d{2})?\b)))"
    r"\s+(\d{1,2})(?:(?::|\.|h\s*)(\d{2}))?\s*h?\b(?![.,]\d)(?!\s*(?:kg|kilos?|ml|cc|mg)\b)"
    r"(?:\s*(de la tarde|de la noche|de la madrugada|de la manana|pm|am|du soir|du matin|"
    r"de l'apres-midi))?"
)
_LATER_HALF = {"de la tarde", "de la noche", "pm", "du soir", "de l'apres-midi"}
#: Said after a 12, these make it midnight: «a las 12 de la noche» is 00:00, not noon.
_MIDNIGHT = {"de la noche", "de la madrugada", "am"}
#: The part of the day said away from the hour («esta mañana a las 8»), and the
#: hours it can be. «Anoche» is besides never after this morning.
_LAST_NIGHT = re.compile(r"\b(?:anoche|last night)\b")
_PART_OF_DAY: tuple[tuple[re.Pattern[str], frozenset[int]], ...] = (
    (re.compile(r"\b(?:(?:esta|por la) manana|(?:this|in the) morning|ce matin)\b"),
     frozenset(range(0, 13))),
    (re.compile(r"\b(?:(?:esta|por la) tarde|(?:this|in the) afternoon|cet(?:te)? apres-midi)\b"),
     frozenset(range(12, 22))),
    (re.compile(r"\b(?:anoche|(?:esta|por la|de) noche|last night|tonight|at night|"
                r"cette nuit|la nuit)\b"),
     frozenset((*range(19, 24), *range(0, 9)))),
)
_YESTERDAY = re.compile(r"\b(?:ayer|yesterday|hier)\b")
_TODAY = re.compile(r"\b(?:hoy|today|aujourd'hui)\b")


def _hour_said(m: re.Match) -> tuple[int, int, str | None] | None:
    """(hour, minute, period) of a `_CLOCK` match, as written on a 24 h clock.

    Twelve is where the two halves of the day meet: «12 de la noche», «12 de la
    madrugada» and «12 am» are 00:00. Until 2026-12-14 they were read as 12:00,
    so a feed at midnight was stored at noon (of the day before, when she wrote
    it in the morning)."""
    hour, minute, period = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if hour > 23 or minute > 59:
        return None
    if hour == 12 and period in _MIDNIGHT:
        hour = 0
    elif period in _LATER_HALF and hour < 12:
        hour += 12
    return hour, minute, period


def _when(n: str, now: datetime) -> tuple[datetime, bool]:
    """(when, timed): the moment she means, in `now`'s time zone. Defaults to now.

    «Ayer» with no hour is yesterday and nothing more: stored at midday and read
    as the day alone, like any day she names. It used to take the minute she was
    writing at («ayer pesó 6,2 kg» at 15:37 read back as "ayer a las 15:37"), an
    hour she never said."""
    yesterday = _YESTERDAY.search(n) is not None
    day = now - timedelta(days=1) if yesterday else now
    m = _CLOCK.search(n)
    clock = _hour_said(m) if m is not None else None
    if clock is None:
        if yesterday:
            return datetime.combine(day.date(), MIDDAY, tzinfo=now.tzinfo), False
        return now, True
    hour, minute, period = clock
    if period is None and yesterday:
        hour = _hour_of_part(n, hour)
    candidate = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if period is not None or yesterday:
        # Said with a period, or about yesterday: the hour as written.
        at = candidate if candidate <= now + MAX_AHEAD else candidate - timedelta(days=1)
        return at, True
    return _latest_reading(n, candidate, now), True


def _part_hours(n: str) -> frozenset[int] | None:
    """The hours of the one part of the day the line names, or None."""
    parts = [hours for words, hours in _PART_OF_DAY if words.search(n)]
    return parts[0] if len(parts) == 1 else None


def _hour_of_part(n: str, hour: int) -> int:
    """The hour on a day she names, which is taken as written («ayer a las 9» is
    09:00) unless the part of the day says the other one: «ayer por la tarde a
    las 4» was 04:00."""
    part = _part_hours(n)
    if part is None or not 0 < hour <= 12 or hour in part:
        return hour
    return next((h for h in (hour % 12 + 12, hour % 12) if h in part), hour)


def _latest_reading(n: str, candidate: datetime, now: datetime) -> datetime:
    """A bare hour is the latest moment, already past, of its two readings on a
    twelve-hour clock (Santiago, 2026-12-15, question 29).

    "A las 4" at six in the evening is 16:00, and "a las 12" at 09:30 is last
    midnight: it was noon of the day before, because twelve was the one hour
    with a single reading. When neither has happened today she means yesterday
    (a dose "a las 22" noted the next morning). An hour over 12 or written as 0
    has one reading: «a las 00:30» is never 12:30.

    An hour with its part of the day is not a bare one: «esta mañana a las 8»,
    written at nine in the evening, was stored at 20:00, and «anoche a las 11»,
    written after lunch, at 11:00 of today."""
    hour = candidate.hour
    hours = (hour % 12, hour % 12 + 12) if 0 < hour <= 12 else (hour,)
    readings = [candidate.replace(hour=h) - timedelta(days=back)
                for back in (0, 1) for h in hours]
    part = _part_hours(n)
    if part is not None:
        readings = [r for r in readings if r.hour in part] or readings
    limit = now + MAX_AHEAD
    if _LAST_NIGHT.search(n):
        limit = min(limit, now.replace(hour=9, minute=0, second=0, microsecond=0))
    return max((r for r in readings if r <= limit), default=min(readings))


# --- the day she names --------------------------------------------------------------
# Patterns are accent-free, like everything `normalize` hands them.

_MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
    "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11,
    "diciembre": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
    "oct": 10, "nov": 11, "dec": 12,
    "janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
    "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12,
}
_COUNTS = {
    "un": 1, "una": 1, "uno": 1, "une": 1, "a": 1, "an": 1, "one": 1,
    "dos": 2, "two": 2, "deux": 2, "tres": 3, "three": 3, "trois": 3,
    "cuatro": 4, "four": 4, "quatre": 4, "cinco": 5, "five": 5, "cinq": 5,
    "seis": 6, "six": 6, "siete": 7, "seven": 7, "sept": 7, "ocho": 8, "eight": 8,
    "huit": 8, "nueve": 9, "nine": 9, "neuf": 9, "diez": 10, "ten": 10, "dix": 10,
    "once": 11, "eleven": 11, "onze": 11, "doce": 12, "twelve": 12, "douze": 12,
}
#: Unit -> (days, months) per one of it.
_UNITS = {
    "dia": (1, 0), "dias": (1, 0), "day": (1, 0), "days": (1, 0), "jour": (1, 0),
    "jours": (1, 0), "semana": (7, 0), "semanas": (7, 0), "week": (7, 0), "weeks": (7, 0),
    "semaine": (7, 0), "semaines": (7, 0), "mes": (0, 1), "meses": (0, 1), "month": (0, 1),
    "months": (0, 1), "mois": (0, 1), "ano": (0, 12), "anos": (0, 12), "year": (0, 12),
    "years": (0, 12), "an": (0, 12), "ans": (0, 12),
}


def _alternation(words) -> str:
    return "|".join(sorted(words, key=len, reverse=True))


_COUNT = rf"(\d{{1,3}}|{_alternation(_COUNTS)})"
_UNIT = rf"({_alternation(_UNITS)})"
_MONTH = rf"({_alternation(_MONTHS)})"
_AT_BIRTH = re.compile(
    r"\b(?:al nacer|nada mas nacer|al nacimiento|en el nacimiento|cuando nacio|at birth|"
    r"when (?:she|he|they) was born|a la naissance|quand (?:il|elle) est nee?)\b"
)
# An age, so a day after birth: "a los 2 meses", "con 4 meses", "at 2 months", "à 2 mois".
# "con" only with months («con 2 días de fiebre» is how long, not when), and never
# "il a 2 mois": he IS two months old, which is today. Nor the "a 3 jours" inside
# «il y a 3 jours qu'elle a 38,5», which `_AGO` leaves alone as a duration.
_AT_AGE = re.compile(
    rf"\b(?:a los|a las|at|(?<!il )(?<!elle )(?<!on )(?<!il y )a)\s+{_COUNT}\s+{_UNIT}\b"
    rf"|\bcon\s+{_COUNT}\s+(mes(?:es)?)\b")
# How long, not when: «desde hace 3 días», "since 3 days ago". Read as dates, they
# put the fever she has today on a day three days back (review of the stack,
# 2026-12-14). With a «que» it depends on the verb: `_AGO_THAT`.
_AGO = re.compile(
    rf"\b(?<!desde )(?:hace|il y a)\s+{_COUNT}\s+{_UNIT}\b(?!\s+qu(?:e\b|'))"
    rf"|\b(?<!since ){_COUNT}\s+{_UNIT}\s+ago\b")
# «Hace 3 días que le pusieron la vacuna» is a date and «hace 3 días que tiene
# 38,5» is how long: the same words, told apart by the verb that follows. Every
# «que» was left alone until Santiago settled it on 2026-12-15 (question 28), so
# a vaccine of Friday was noted on Monday.
_AGO_THAT = re.compile(
    rf"\b(?<!desde )(?:hace|il y a|ca fait|voila)\s+(?:ya\s+|deja\s+)?{_COUNT}\s+{_UNIT}"
    rf"\s+qu(?:e\b|')"
    rf"|\b(?<!for ){_COUNT}\s+{_UNIT}\s+since\b")
# What is still going on, in the present or not happening: that is how long. Only
# the verbs a line about a baby uses; anything else after «que» is an event.
_GOING_ON = re.compile(
    r"\b(?:no|apenas|tiene|tienen|tengo|lleva|llevamos|llevan|sigue|siguen|anda|va|"
    r"estan|estamos|esta(?! (?:vacuna|dosis|toma|medicina|manana|tarde|noche|semana|vez))|"
    r"hay|hace|come|duerme|toma|vomita|llora|tose|pesa|mide|duele|noto|veo|doy|damos|"
    r"rechaza|moquea|"
    r"is|isn't|hasn't|won't|doesn't|keeps|still|eats|sleeps|weighs|has (?=an? |\d|fever)|"
    r"ne|est (?=malade|enrhume|fatigue|chaud)|a (?=\d|de la |du |des |un |une |mal )|"
    r"tousse|vomit|pleure|mange|dort|pese|mesure|prend|(?<!a )(?<!ont )(?<!ai )fait|garde)\b|\bn'")
# In the second half of the line, what is of today or yesterday and not of that day.
_ANOTHER_MOMENT = re.compile(
    r"\b(?:hoy|ahora|ayer|today|now|yesterday|aujourd'hui|maintenant|hier|ha|han|has|have)\b")
_CLAUSE = re.compile(r"[;:]|[,.](?!\d)|\b(?:y|e|pero|and|but|et|mais)\b")
#: «de 2 a 3 días»: the "a 3 días" of a range is no age.
_RANGE_BEFORE = re.compile(rf"\bde\s+{_COUNT}\s+$")
_TWO_DAYS_AGO = re.compile(
    r"\b(?:anteayer|antes de ayer|the day before yesterday|avant-hier|avant hier)\b")
_DAY_MONTH = re.compile(
    rf"\b(\d{{1,2}})(?:er|st|nd|rd|th)?\s+(?:de\s+|of\s+)?{_MONTH}\b"
    rf"(?:,?\s+(?:de\s+|del\s+)?(\d{{4}}))?")
_MONTH_DAY = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?")
# 12/10 only after an article ("el 12/10"), or with its year: "1/2 biberón" is half.
_NUMERIC = re.compile(
    r"\b(?:el|del|dia|on|the|le|du)\s+(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?\b"
    r"|\b(\d{1,2})/(\d{1,2})/(\d{4})\b")


def says_at_birth(text: str) -> bool:
    """Whether her words date themselves by the birth («al nacer pesó 3,2 kg»)."""
    return _AT_BIRTH.search(normalize(text)) is not None


class _Out:
    """A day she named that this record cannot hold: before the birth, not come
    yet, or "al nacer" on a profile with no date of birth."""


OUT = _Out()


def _count(word: str) -> int:
    return int(word) if word.isdigit() else _COUNTS[word]


def _shift(day: date, count: int, unit: str) -> date:
    days, months = _UNITS[unit]
    if months:
        year, month = divmod(day.month - 1 + count * months, 12)
        year, month = day.year + year, month + 1
        return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
    return day + timedelta(days=count * days)


def _calendar_day(day: int, month: int, year: str | None, today: date) -> date | None:
    """12 October with its year, or the latest 12 October that is not after today."""
    if year:
        try:
            return date(int(year) + (2000 if len(year) == 2 else 0), month, day)
        except ValueError:
            return None
    for back in range(5):  # 29 February waits for its leap year
        try:
            candidate = date(today.year - back, month, day)
        except ValueError:
            continue
        if candidate <= today:
            return candidate
    return None


def _pair(m: re.Match) -> tuple[str, str]:
    """(count, unit) from a pattern with two alternatives of two groups each."""
    return (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))


def _dates_the_line(after: str) -> bool | None:
    """Whether «hace 3 días que» dates what the line says, from the words after it.

    False for how long («que tiene 38,5», «que no hace caca») and for an event
    that is only the background of a reading of now: in «hace 3 días que le
    pusieron la vacuna y hoy tiene 37,8» the day is the vaccine's, and the 37,8
    stored three days back would be a fever on the wrong day. None when each half
    has its own number («que pesó 6,8 y hoy pesa 7»): two days, no telling which."""
    cut = _CLAUSE.search(after)
    head, tail = (after[:cut.start()], after[cut.end():]) if cut else (after, "")
    if _GOING_ON.search(head):
        return False
    if re.search(r"\d", tail) and (_GOING_ON.search(tail) or _ANOTHER_MOMENT.search(tail)):
        # «La vacuna de los 4 meses» is a name, not a reading.
        told = re.sub(rf"\b{_COUNT}\s+{_UNIT}\b", " ", head)
        return None if re.search(r"\d", told) else False
    return True


def _day_named(n: str, today: date, born: date | None) -> tuple[date, str] | _Out | None:
    """The day the line names and the line without those words, None when it names
    none, or OUT. The words go before the clock is read: «à 2 mois» is no 02:00.
    "Ago" before "at": «il y a 2 jours» also holds «a 2 jours»."""
    def found(day: date | None, m: re.Match) -> tuple[date, str] | _Out:
        return OUT if day is None else (day, f"{n[:m.start()]} {n[m.end():]}")

    if (m := _AT_BIRTH.search(n)) is not None:
        return found(born, m)
    if (m := _AGO.search(n)) is not None:
        count, unit = _pair(m)
        return found(_shift(today, -_count(count), unit), m)
    if (m := _AGO_THAT.search(n)) is not None:
        dates = _dates_the_line(n[m.end():])
        if dates is None:
            return OUT
        if dates:
            count, unit = _pair(m)
            return found(_shift(today, -_count(count), unit), m)
    m = next((m for m in _AT_AGE.finditer(n) if not _RANGE_BEFORE.search(n[:m.start()])), None)
    if m is not None:
        count, unit = _pair(m)
        return found(_shift(born, _count(count), unit) if born else None, m)
    if (m := _TWO_DAYS_AGO.search(n)) is not None:
        return found(today - timedelta(days=2), m)
    if (m := _DAY_MONTH.search(n)) is not None:
        return found(_calendar_day(int(m.group(1)), _MONTHS[m.group(2)], m.group(3), today), m)
    if (m := _MONTH_DAY.search(n)) is not None:
        return found(_calendar_day(int(m.group(2)), _MONTHS[m.group(1)], m.group(3), today), m)
    if (m := _NUMERIC.search(n)) is not None:
        day, month, year = m.group(1, 2, 3) if m.group(1) else m.group(4, 5, 6)
        if not 1 <= int(month) <= 12:
            return OUT
        return found(_calendar_day(int(day), int(month), year, today), m)
    return None


def _known(born: date | None, now: datetime) -> date | None:
    """A date of birth still to come (a typo, a pregnancy) is one we do not know:
    with it as the floor every card was one the write could only refuse."""
    return born if born is not None and born <= now.date() else None


def _floor(now: datetime, born: date | None) -> datetime:
    """The first moment this record holds: the day she was born, or a week back
    when that is unknown. Midnight in both cases. The week used to be counted to
    the minute, against notes stored at 12:00, so «hace una semana pesó 6,8 kg»
    was a weight when written at 10:00 and a note with no number at 15:00."""
    born = _known(born, now)
    first = born if born is not None else now.date() - MAX_AGE
    return datetime.combine(first, time.min, tzinfo=now.tzinfo)


def _holds(at: datetime, now: datetime, born: date | None) -> bool:
    """Whether this record can hold a moment: from birth (a week back when the date
    of birth is unknown) to now. The card and the write check the same thing."""
    return _floor(now, born) <= at <= now + MAX_AHEAD


def _clock_on(rest: str) -> tuple[int, int] | None:
    """The hour written in the line, as written ("a las 10 de la noche": 22:00)."""
    m = _CLOCK.search(rest)
    clock = _hour_said(m) if m is not None else None
    if clock is None:
        return None
    hour, minute, period = clock
    return (hour if period is not None else _hour_of_part(rest, hour)), minute


def _another_day(rest: str, day: date, today: date, born: date | None) -> bool:
    """Whether the line, beyond the day it names, points at a second one: «hoy»
    or «ayer» when the day named is neither, or another date. `rest` is the line
    without the words of the first day."""
    if _TODAY.search(rest) and day != today:
        return True
    if _YESTERDAY.search(rest) and day != today - timedelta(days=1):
        return True
    return _day_named(rest, today, born) is not None


def _moment(n: str, now: datetime, born: date | None) -> tuple[datetime, bool, bool] | _Out:
    """(when, timed, named): the moment the line means. `named` when she said the
    day herself. OUT for a day this record cannot hold, and for a line that
    names two days: «hoy ha pesado 7,2 kg, al nacer pesó 3,2 kg» put today's
    7,2 kg on the day she was born, because the day and the value were each
    read from their first mention (review of the stack, 2026-12-14)."""
    born = _known(born, now)
    named = _day_named(n, now.date(), born)
    if named is None:
        # A baby born today, «a las 22 ha tomado 30 ml» written at 09:05: the
        # rules read yesterday at 22:00, before she was born, a card the write
        # could only refuse. Checked here like a named day.
        at, timed = _when(n, now)
        return (at, timed, False) if _holds(at, now, born) else OUT
    if isinstance(named, _Out):
        return OUT
    day, rest = named
    if _another_day(rest, day, now.date(), born):
        return OUT
    clock = _clock_on(rest)
    if clock is not None:
        at, timed = datetime.combine(day, time(*clock), tzinfo=now.tzinfo), True
    else:
        at, timed = datetime.combine(day, MIDDAY, tzinfo=now.tzinfo), False
        if day == now.date():
            # Today named by its date before midday stays in the past. Only today:
            # this `min` used to pull every day still to come back to now, so «a
            # los 12 meses pesó 9,5 kg» of a four-month-old was today's weight.
            at = min(at, now)
    return (at, timed, True) if _holds(at, now, born) else OUT


def _growth_in(n: str) -> dict[str, list[float]]:
    """Every weight (kg), length and head circumference (cm) the line states."""
    found: dict[str, list[float]] = {"weight": [], "length": [], "head": []}
    for m in _WEIGHT_KG.finditer(n):
        if not _CHANGED.search(n[:m.start()]):
            found["weight"].append(_num(m.group(1)))
    if _WEIGHS.search(n):
        for m in _WEIGHT_G.finditer(n):
            if not _CHANGED.search(n[:m.start()]):
                grams = int(re.sub(r"[.,]", "", m.group(1)))
                found["weight"].append(round(grams / 1000, 3))
    for m in _CM_VALUE.finditer(n):
        before, after = n[:m.start()], n[m.end():]
        if _HEAD_AFTER.search(after):
            kind = "head"
        elif _LENGTH_AFTER.search(after) or _LENGTH_NOUN_BEFORE.search(before):
            kind = "length"
        elif _HEAD_BEFORE.search(before):
            kind = "head"  # before the verb: «le han medido la cabeza, 43 cm»
        elif _LENGTH_VERB_BEFORE.search(before):
            kind = "length"
        else:
            continue
        found[kind].append(_num(m.group(1)))
    for pattern in (_HEAD_BARE, _HEAD_BARE_AFTER):
        for m in pattern.finditer(n):
            found["head"].append(_num(m.group(1)))
    return found


def _reading(n: str, message: str) -> tuple[str, float, str] | None:
    """(kind, value, unit) the rules read in a line, range not checked yet."""
    if (m := _MEDICATION.search(n)) is not None:
        return "medication", _num(m.group(1)), m.group(2)
    growth = _growth_in(n)
    # «Perímetro craneal 38» is a head, not a fever: the bare number the guard
    # would read as a temperature is the one the line just named.
    if (t := temperature_in(message)) is not None and t not in growth["head"]:
        return "temperature", t, "°C"
    for kind in ("weight", "head", "length"):
        if growth[kind]:
            return kind, growth[kind][0], GROWTH_UNITS[kind]
    if (m := _FEED_ML.search(n)) is not None:
        return "feed", _num(m.group(1)), "ml"
    if _AWAKE.search(n) and (m := _HOURS.search(n)) is not None:
        return "sleep", _num(m.group(1)), "h_awake"
    if _SLEEP_VERB.search(n):
        if (m := _HOURS.search(n)) is not None:
            return "sleep", _num(m.group(1)), "h"
        if (m := _MINUTES.search(n)) is not None:
            return "sleep", _num(m.group(1)), "min"
    if (m := _STOOL.search(n)) is not None:
        return "stool", _num(m.group(1)), "count"
    if (m := _NAPPY.search(n)) is not None:
        return "nappy", _num(m.group(1)), "count"
    if _VOMIT.search(n) and (m := _TIMES.search(n)) is not None:
        return "symptom", _num(m.group(1)), "count"
    if (m := _SPOONS.search(n)) is not None:
        return "feed", _num(m.group(1)), "spoon"
    if _FEED_WORD.search(n) and (m := _TIMES.search(n)) is not None:
        return "feed", _num(m.group(1)), "count"
    return None


#: The pattern that reads each kind of value, to tell when a line holds two.
#: Growth is not here: `_growth_in` already lists each kind's values.
_READ_BY: dict[str, re.Pattern[str]] = {
    "ml": _FEED_ML, "h": _HOURS, "h_awake": _HOURS, "min": _MINUTES, "spoon": _SPOONS,
}
_COUNTED_BY: dict[str, re.Pattern[str]] = {
    "stool": _STOOL, "nappy": _NAPPY, "feed": _TIMES, "symptom": _TIMES,
}
# A number that can be a temperature and carries no other unit, as the guard reads
# it (clinical/red_flags._TEMPERATURE_BARE), with or without its decimal.
_TEMPERATURE_LIKE = re.compile(
    r"(?<![\d,./])(?:3[4-9]|4[0-3])(?:[.,]\d)?(?![\d,./])"
    r"(?!\s*(?:mes|month|mois|semana|week|semaine|dia|day|jour|ano|year|an\b|h\b|hora|hour|"
    r"heure|min|cm|mm|kg|kilo|g\b|ml|cc|mg|l\b|%))")


def _read_twice(n: str, kind: str, unit: str) -> bool:
    """Whether the line holds a second value of the kind the rules just read."""
    if kind in GROWTH_UNITS:
        return len(_growth_in(n)[kind]) > 1
    if kind == "temperature":
        pattern = _TEMPERATURE_LIKE
    elif kind == "medication":
        pattern = _MEDICATION
    elif unit == "count":
        pattern = _COUNTED_BY[kind]
    else:
        pattern = _READ_BY[unit]
    return len(pattern.findall(n)) > 1


def extract_by_rules(message: str, *, now: datetime, born: date | None = None,
                     weeks: int | None = None) -> RecordDraft | None:
    """One observation read without a model, or None when the rules cannot tell.

    A line with a day of its own and two values of one kind («ha pesado 7 kg,
    hace 2 semanas pesaba 6,5 kg») keeps her words as a note with no number: the
    rules read the first value and the first day, which is how today's 7 kg was
    stored two weeks back (review of the stack, 2026-12-14). Which value goes
    with which day is hers to say, one line each."""
    n = normalize(message)
    text = message.strip()[:MAX_TEXT]
    moment = _moment(n, now, born)
    if isinstance(moment, _Out):
        return RecordDraft("note", None, None, now, text)
    at, timed, named = moment
    reading = _reading(n, message)
    if reading is None:
        return None
    kind, value, unit = reading
    # «Ayer» is a day of its own too, though `_when` reads it and not
    # `_day_named`: «mide 68 cm y ayer medía 67» was 68 cm, yesterday.
    if (named or _YESTERDAY.search(n)) and _read_twice(n, kind, unit):
        return RecordDraft("note", None, None, now, text)
    if not _in_range(kind, value, unit, at=at, born=born, weeks=weeks):
        return None
    also = _also(n, kind, at=at, born=born, weeks=weeks)
    return RecordDraft(kind, value, unit, at, text, timed, also)


def _also(n: str, kind: str, *, at: datetime, born: date | None,
          weeks: int | None) -> tuple[tuple[str, float, str], ...]:
    """The other growth measurements of a check-up line, for the same card.

    A check-up gives three numbers and she writes them in one breath: «pesa 7,2
    kg, mide 68 cm y 43 de perímetro craneal». The rules read the first and the
    card said "Peso: 7,2 kg": the other two were gone without a word. Each kind
    said once and in range, or it is left out: two lengths in one line are not
    a measurement the code can pick between.
    """
    if kind not in GROWTH_UNITS:
        return ()
    growth = _growth_in(n)
    return tuple(
        (other, growth[other][0], unit) for other, unit in GROWTH_UNITS.items()
        if other != kind and len(growth[other]) == 1
        and _in_range(other, growth[other][0], unit, at=at, born=born, weeks=weeks)
    )


def dated_reading(message: str) -> bool:
    """A reading the rules can store, said with its own day: «al nacer pesó 3,2 kg»,
    «hace 3 semanas pesó 6,8». The route node sends such a line to `record` by
    rule: the past tense there is the preterite («pesó», «tomó»), which its
    compound-past rule («ha tenido») does not read."""
    n = normalize(message)
    return _day_named(n, date.today(), None) is not None and _reading(n, message) is not None


def growth_reading(message: str) -> bool:
    """A length or a head circumference the rules can store: «talla 68 cm, PC 43».
    The route node sends it to `record` by rule. A check-up is written as a
    list of nouns with no verb, which its «pesa 7 kg» / «mide 68 cm» rule does
    not read, and without a model such a line was answered as a question."""
    growth = _growth_in(normalize(message))
    return bool(growth["length"] or growth["head"])


def plausible_weight(kg: float, day: date, born: date | None,
                     weeks: int | None = None) -> bool:
    """Whether a weight can be hers on that day: the range, and a very small one
    only in her first weeks (`SMALL_WEIGHT_KG`), which for a preterm are counted
    from the day she was due. `weeks` is her gestation at birth; not known, she
    is read as born at term. With no date of birth nobody can say it was then,
    so it stays in her words, with no number on the curve."""
    low, high = RANGES[("weight", "kg")]
    if not low <= kg <= high:
        return False
    if kg >= SMALL_WEIGHT_KG:
        return True
    if born is None:
        return False
    early = TERM_WEEKS - weeks if weeks is not None and weeks < PRETERM_BEFORE_WEEKS else 0
    return born <= day <= born + timedelta(weeks=early) + SMALL_WEIGHT_AGE


def _in_range(kind: str, value: float, unit: str | None, *, at: datetime,
              born: date | None, weeks: int | None) -> bool:
    bounds = RANGES.get((kind, unit or ""))
    if bounds is None or not bounds[0] <= value <= bounds[1]:
        return False
    return kind != "weight" or plausible_weight(value, at.date(), born, weeks)


# --- extraction: model ------------------------------------------------------------

_MODEL_PROMPT = """A parent writes ONE line to note something about their baby.
Return a single JSON object and nothing else:
{{"kind": "<one of {kinds}>", "value": <number or null>, "unit": "<one of {units} or null>"}}
temperature in °C; feed in ml, min, count or spoon; sleep in h, min or h_awake;
stool, nappy and symptom episodes as count; weight in kg; length and head (head
circumference) in cm; medication in ml or mg.
If nothing fits, kind "note" with value null. Never explain. JSON only."""


class _ModelRecord(BaseModel):
    """What the model may say about a line: what it is and how much. Never when:
    an answer that still carries "time" or "day" parses, and both are dropped."""

    kind: str
    value: float | None = None
    unit: str | None = None


CompleteJson = Callable[..., Awaitable[str]]


async def extract_by_model(
    message: str, *, locale: str, now: datetime, complete_json: CompleteJson,
    provider: str | None = None, born: date | None = None, weeks: int | None = None,
) -> RecordDraft | None:
    units = sorted({u for (_, u) in RANGES})
    system = _MODEL_PROMPT.format(kinds=", ".join(WRITTEN_KINDS), units=", ".join(units))
    raw = await complete_json(system, f"[{locale}] {message.strip()}", provider=provider)
    try:
        data = _ModelRecord.model_validate(json.loads(raw.strip().strip("`")))
    except (ValueError, ValidationError, TypeError):
        return None
    if data.kind not in WRITTEN_KINDS:
        return None
    n = normalize(message)
    if data.kind == "weight" and _CHANGED_ANYWHERE.search(n):
        # «Ha engordado 300 g»: the rules left that number alone because it is a
        # change, and a model that calls it her weight puts 0,3 kg on the curve.
        return None
    # The moment is read by the rules, the same way for every line, and never by
    # the model. Until this fix the model was asked for "time" and "day" and its
    # answer became `observed_at` whenever she had named no day: an hour she never
    # wrote, stored on her child's record and drawn on the curve. With no day and
    # no hour in her words the note is of now, and the card shows it before saving.
    moment = _moment(n, now, born)
    if isinstance(moment, _Out):
        return None
    at, timed, _ = moment
    text = message.strip()[:MAX_TEXT]
    if data.value is None:
        if data.kind not in VALUELESS:
            return None
        return RecordDraft(data.kind, None, None, at, text, timed)
    if not _in_range(data.kind, data.value, data.unit, at=at, born=born, weeks=weeks):
        return None
    return RecordDraft(data.kind, float(data.value), data.unit, at, text, timed)


async def extract_record(
    message: str, *, locale: str, now: datetime, complete_json: CompleteJson | None = None,
    provider: str | None = None, born: date | None = None, weeks: int | None = None,
) -> RecordDraft:
    """Rules, then the model, then a note: never None, never an invented number.
    `born` is the child's date of birth: the floor of the day she may name.
    `weeks`, her gestation at birth: until when a very small weight is hers."""
    draft = extract_by_rules(message, now=now, born=born, weeks=weeks)
    if draft is not None:
        return draft
    if complete_json is None:
        from adelia.agent.route import _complete_json as complete_json
    try:
        with usage.json_purpose("record"):
            draft = await extract_by_model(
                message, locale=locale, now=now, complete_json=complete_json, provider=provider,
                born=born, weeks=weeks,
            )
    except Exception as exc:  # noqa: BLE001 - a dead model costs the structure, not the note
        logger.info("record: model extraction unavailable (%s)", type(exc).__name__)
        draft = None
    if draft is not None:
        return draft
    moment = _moment(normalize(message), now, born)
    at, timed = (now, True) if isinstance(moment, _Out) else moment[:2]
    return RecordDraft("note", None, None, at, message.strip()[:MAX_TEXT], timed)


# --- the guard on the value ------------------------------------------------------


def value_flag(draft: RecordDraft, *, age_months: int | None):
    """The red flag a recorded value raises on its own, or None.

    The synthetic line carries the number and its unit and nothing else: the
    word "fiebre" alone fires the under-3-months rule (NG143 1.1.6), and
    here the question is what THIS reading means.
    """
    if draft.kind != "temperature" or draft.value is None:
        return None
    return red_flags.detect(f"{draft.value:.1f} °C", age_months=age_months)


# --- the card, the args, the reply ---------------------------------------------------

_KIND_LABEL = {
    "es": {"temperature": "Temperatura", "feed": "Toma", "sleep": "Sueño",
           "stool": "Deposiciones", "nappy": "Pañales mojados", "weight": "Peso",
           "length": "Talla", "head": "Perímetro craneal",
           "symptom": "Síntoma", "medication": "Medicación", "vaccine": "Vacuna",
           "note": "Nota", "milestone": "Ya lo hace"},
    "en": {"temperature": "Temperature", "feed": "Feed", "sleep": "Sleep", "stool": "Stools",
           "nappy": "Wet nappies", "weight": "Weight", "length": "Length",
           "head": "Head circumference", "symptom": "Symptom",
           "medication": "Medicine", "vaccine": "Vaccine", "note": "Note",
           "milestone": "Does it now"},
    "fr": {"temperature": "Température", "feed": "Repas", "sleep": "Sommeil",
           "stool": "Selles", "nappy": "Couches mouillées", "weight": "Poids",
           "length": "Taille", "head": "Périmètre crânien",
           "symptom": "Symptôme", "medication": "Médicament", "vaccine": "Vaccin",
           "note": "Note", "milestone": "Sait le faire"},
}
_UNIT_WORD = {
    "es": {"count": "", "spoon": "cucharadas", "h_awake": "h despierto"},
    "en": {"count": "", "spoon": "spoons", "h_awake": "h awake"},
    "fr": {"count": "", "spoon": "cuillères", "h_awake": "h éveillé"},
}
_CARD_TITLE = {"es": "¿Lo anoto así?", "en": "Shall I note it like this?",
               "fr": "Je le note comme ça ?"}
_ALREADY = {"es": "Ya está anotado", "en": "Already noted", "fr": "C’est déjà noté"}
_ALREADY_WITH = {"es": "Ya está anotado: {what}.", "en": "Already noted: {what}.",
                 "fr": "Déjà noté\u00a0: {what}."}
_NOW_SAYS = {"es": "Ahora pone {what}.", "en": "It now says {what}.",
             "fr": "Il est noté {what}."}
_NOTED = {"es": "Anotado: ", "en": "Noted: ", "fr": "C’est noté : "}
_BEFORE = {"es": " La anterior: ", "en": " The one before: ", "fr": " La précédente : "}


def _lang(locale: str) -> str:
    return locale if locale in _KIND_LABEL else "es"


def _number(value: float, lang: str, decimals: int = 2) -> str:
    text = f"{value:.{decimals}f}".rstrip("0").rstrip(".")
    return text.replace(".", ",") if lang in ("es", "fr") else text


def _value_text(draft: RecordDraft, lang: str) -> str | None:
    if draft.value is None:
        return None
    unit = _UNIT_WORD[lang].get(draft.unit or "", draft.unit or "")
    space = " " if lang == "fr" else " "
    # A weight to the gram: «3205 g» at birth read back as "3,21 kg", five
    # grams she never had. Everything else keeps two decimals.
    decimals = 3 if draft.unit == "kg" else 2
    return f"{_number(draft.value, lang, decimals)}{space}{unit}".strip()


def _parts(draft: RecordDraft) -> list[RecordDraft]:
    """The draft and the measurements noted with it, each as a draft of its own."""
    return [replace(draft, also=()),
            *(RecordDraft(kind, value, unit, draft.observed_at, draft.text, draft.timed)
              for kind, value, unit in draft.also)]


# --- the birth, noted once --------------------------------------------------------


def is_at_birth(draft: RecordDraft, born: date | None) -> bool:
    """Whether this is what she measured when she was born: a growth kind on that
    day, with no hour or with the birth in her words. «Pesa 3,1 kg» written that
    same evening is another weighing, and stays one."""
    if born is None or draft.kind not in GROWTH_UNITS:
        return False
    # The draft carries Madrid's zone (graph.LOCAL_TZ), as the day was read in it;
    # one back from the browser keeps its offset.
    return draft.observed_at.date() == born and (not draft.timed or says_at_birth(draft.text))


def same_number(written: float, noted: float, kind: str) -> bool:
    """«3,2» is the 3,205 kg of the sign-up form, at the precision she wrote it.
    Never coarser than 100 g for a weight: «3 kg» is not 3,4."""
    decimals = len(f"{written:g}".partition(".")[2])
    step = 10.0 ** -(max(decimals, 1) if kind == "weight" else decimals)
    return abs(noted - written) <= step / 2 + 1e-9


@dataclass(frozen=True)
class BirthCheck:
    """A draft against what her record already holds of the day she was born."""

    #: What is left to note, None when everything was there.
    draft: RecordDraft | None
    #: Already noted, with the number the record has.
    same: tuple[RecordDraft, ...] = ()
    #: Noted at birth with another number: confirming the card corrects it.
    other: tuple[RecordDraft, ...] = ()


def against_birth(draft: RecordDraft, noted: list[RecordDraft], *,
                  born: date | None) -> BirthCheck:
    """What she writes of the birth is noted once (Santiago, 2026-12-15, question
    31). The sign-up form keeps her weight, and «al nacer pesó 3,2 kg» written
    later put a second one on the same day of her curve.

    A different number is not a second birth weight either: it is the first one
    put right. The card says which one the record has, and only her «Sí» changes
    it (services/birth.note_at_birth)."""
    if not is_at_birth(draft, born):
        return BirthCheck(draft)
    left: list[RecordDraft] = []
    same: list[RecordDraft] = []
    other: list[RecordDraft] = []
    for part in _parts(draft):
        rows = [row for row in noted if row.kind == part.kind and row.value is not None]
        match = next((r for r in rows
                      if same_number(part.value or 0.0, r.value or 0.0, part.kind)), None)
        if match is not None:
            same.append(match)
            continue
        left.append(part)
        # One weighed later that day, with its hour, is not the one at birth.
        other += [r for r in rows if not r.timed][-1:]
    if not left:
        return BirthCheck(None, tuple(same))
    first, *rest = left
    return BirthCheck(
        replace(first, also=tuple((p.kind, p.value or 0.0, p.unit or "") for p in rest)),
        tuple(same), tuple(other))


def _named_value(draft: RecordDraft, lang: str) -> str:
    return f"{_KIND_LABEL[lang][draft.kind].lower()} {_value_text(draft, lang)}"


def noted_card(check: BirthCheck, *, locale: str, now: datetime) -> dict:
    """The card of a birth already noted: the same card, with nothing to confirm."""
    lang = _lang(locale)
    first, *rest = check.same
    shown = replace(first, timed=False,
                    also=tuple((r.kind, r.value or 0.0, r.unit or "") for r in rest))
    return cards.card_noted(uuid4().hex[:12], _ALREADY[lang],
                            summary(shown, locale=locale, now=now))


def birth_confirm_card(check: BirthCheck, *, locale: str, now: datetime) -> dict:
    """The confirmation card, saying first what her record has of the birth."""
    assert check.draft is not None
    lang = _lang(locale)
    card = confirm_card(check.draft, locale=locale, now=now)
    said = [line.format(what=", ".join(_named_value(d, lang) for d in rows))
            for line, rows in ((_ALREADY_WITH[lang], check.same), (_NOW_SAYS[lang], check.other))
            if rows]
    card["payload"]["title"] = " ".join([*said, _CARD_TITLE[lang]])
    return card


def _clock(at: datetime, lang: str) -> str:
    if lang == "fr":
        return f"{at.hour} h {at.minute:02d}"
    return f"{at.hour:02d}:{at.minute:02d}"


def _when_text(at: datetime, now: datetime, lang: str, *, with_time: bool = True) -> str:
    at = at.astimezone(now.tzinfo)
    days = (now.date() - at.date()).days
    clock = _clock(at, lang)
    if days == 0:
        day = {"es": "hoy", "en": "today", "fr": "aujourd’hui"}[lang]
        if not with_time:
            return day
        return f"{day} {({'es': 'a las', 'en': 'at', 'fr': 'à'})[lang]} {clock}"
    if days == 1:
        day = {"es": "ayer", "en": "yesterday", "fr": "hier"}[lang]
    else:
        # The year once it is not this one, as agent/diary writes it: a record from
        # birth spans two of them.
        year = f"/{at.year % 100:02d}" if at.year != now.year else ""
        day = {"es": "el", "en": "on", "fr": "le"}[lang] + f" {at.day:02d}/{at.month:02d}{year}"
    if not with_time:
        return day
    return f"{day} {({'es': 'a las', 'en': 'at', 'fr': 'à'})[lang]} {clock}"


def summary(draft: RecordDraft, *, locale: str, now: datetime) -> str:
    """The entry as the card shows it: "Temperatura: 37,8 °C, hoy a las 16:10"."""
    lang = _lang(locale)
    label = _KIND_LABEL[lang][draft.kind]
    value = _value_text(draft, lang)
    when = _when_text(draft.observed_at, now, lang, with_time=draft.timed)
    colon = " : " if lang == "fr" else ": "
    if draft.also:
        # A check-up: "Peso: 7,2 kg · Talla: 68 cm · Perímetro craneal: 43 cm, hoy".
        what = " · ".join(f"{_KIND_LABEL[lang][part.kind]}{colon}{_value_text(part, lang)}"
                          for part in _parts(draft))
        return f"{what}, {when}"
    return f"{label}{colon}{value}, {when}" if value else f"{label}, {when}"


def entry_text(draft: RecordDraft, *, locale: str) -> str:
    """The entry without its moment, as Historial lists it under its day:
    "Temperatura: 37,8 °C". With no number, her own words ("Síntoma: tos por la
    noche"): the label alone ("Síntoma") would keep the note and lose what it says."""
    lang = _lang(locale)
    colon = " : " if lang == "fr" else ": "
    what = _value_text(draft, lang) or " ".join(draft.text.split())
    return f"{_KIND_LABEL[lang][draft.kind]}{colon}{what}"


def draft_args(draft: RecordDraft) -> dict:
    args = {
        "kind": draft.kind, "value": draft.value, "unit": draft.unit,
        "observed_at": draft.observed_at.isoformat(), "text": draft.text,
    }
    if not draft.timed:
        args["timed"] = False
    if draft.also:
        args["also"] = [{"kind": kind, "value": value, "unit": unit}
                        for kind, value, unit in draft.also]
    return args


def confirm_card(draft: RecordDraft, *, locale: str, now: datetime) -> dict:
    card = cards.card_confirm(uuid4().hex[:12], _CARD_TITLE[_lang(locale)], RECORD_TOOL,
                              draft_args(draft))
    card["payload"]["body"] = summary(draft, locale=locale, now=now)
    return card


def validate_args(args: dict, *, now: datetime, born: date | None = None,
                  weeks: int | None = None) -> RecordDraft | None:
    """The card's args as they came back from the browser, or None if anything is off.
    The moment must be one this record holds: from birth when `born` is known. And
    `weeks` as `extract_record` had them, or the card that proposed the weight of
    a preterm is refused when she says yes."""
    if not isinstance(args, dict):
        return None
    kind, value, unit = args.get("kind"), args.get("value"), args.get("unit")
    text, at_raw, timed = args.get("text"), args.get("observed_at"), args.get("timed", True)
    if kind not in WRITTEN_KINDS or not isinstance(timed, bool):
        return None
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        return None
    try:
        at = datetime.fromisoformat(str(at_raw))
    except ValueError:
        return None
    if at.tzinfo is None or not _holds(at, now, born):
        return None
    also = _valid_also(args.get("also"), kind, at=at, born=born, weeks=weeks)
    if also is None:
        return None
    if value is None:
        if kind not in VALUELESS or unit is not None or also:
            return None
        return RecordDraft(kind, None, None, at, text, timed)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not _in_range(kind, float(value), unit, at=at, born=born, weeks=weeks):
        return None
    return RecordDraft(kind, float(value), unit, at, text, timed, also)


def _valid_also(raw, kind: str, *, at: datetime, born: date | None,
                weeks: int | None) -> tuple[tuple[str, float, str], ...] | None:
    """The card's other measurements, checked like the first; None if anything is
    off. Only growth next to growth, each kind once, each in its range: the list
    comes back from the browser and is as untrusted as the rest of the args."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or not raw or len(raw) >= len(GROWTH_UNITS):
        return None
    if kind not in GROWTH_UNITS:
        return None
    out: list[tuple[str, float, str]] = []
    seen = {kind}
    for item in raw:
        if not isinstance(item, dict):
            return None
        other, value, unit = item.get("kind"), item.get("value"), item.get("unit")
        if other not in GROWTH_UNITS or other in seen or unit != GROWTH_UNITS[other]:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if not _in_range(other, float(value), unit, at=at, born=born, weeks=weeks):
            return None
        seen.add(other)
        out.append((other, float(value), unit))
    return tuple(out)


def recorded_reply(
    draft: RecordDraft, previous: RecordDraft | None, *, locale: str, now: datetime
) -> str:
    """One line: what was noted and, when comparable, the reading before it."""
    lang = _lang(locale)
    value = _value_text(draft, lang) or _KIND_LABEL[lang][draft.kind].lower()
    when = _when_text(draft.observed_at, now, lang, with_time=draft.timed)
    if draft.also:
        # Each number with its name: "7,2 kg, 68 cm, 43 cm" says three things and
        # not which is which. No "the one before": that is one reading's line.
        said = ", ".join(f"{_KIND_LABEL[lang][part.kind].lower()} {_value_text(part, lang)}"
                         for part in _parts(draft))
        return f"{_NOTED[lang]}{said}, {when}."
    line = f"{_NOTED[lang]}{value}, {when}."
    if previous is not None and previous.value is not None and previous.unit == draft.unit:
        same_day = previous.observed_at.astimezone(now.tzinfo).date() == now.date()
        when = _when_text(previous.observed_at, now, lang, with_time=same_day and previous.timed)
        line += f"{_BEFORE[lang]}{when}, {_value_text(previous, lang)}."
    return line


def as_draft(row) -> RecordDraft:
    """An `Observation` row as a draft, for the comparison line."""
    return RecordDraft(row.kind, row.value, row.unit, row.observed_at, row.text,
                       getattr(row, "timed", True))


__all__ = [
    "BirthCheck", "GROWTH_UNITS", "RECORD_TOOL", "RecordDraft", "against_birth", "as_draft",
    "birth_confirm_card", "confirm_card", "dated_reading", "is_at_birth", "noted_card",
    "draft_args", "entry_text", "extract_by_rules", "growth_reading",
    "extract_record", "recorded_reply", "summary", "validate_args", "value_flag",
]
