# apps/api/adelia/agent/pediatrics.py
"""Growth percentiles and the vaccination calendar, by country.

Vaccines (audit 2026-08-31, item 3.9)
-------------------------------------
The v0.1 rule was `due_month <= age + 1`, "overdue" being `due_month < age`,
against a hard-coded Spanish list and nothing else. Run on a healthy,
fully-vaccinated child it returned, at 18 and at 24 months, all ten vaccines
and marked all ten "overdue", including the hepatitis B dose given at birth.
That is a false alarm on the most anxiety-loaded subject a parent has, drawn
on screen as an amber card, and it teaches the parent to ignore the warning
on the day one really is missing.

Three things changed:

* **The window is bounded on both sides.** Pending means the dose is due now
  or within the next two months (`age <= due_month <= age + 2`), not "any
  dose this child has ever been old enough for".
* **The record is consulted.** A dose is only overdue if it is late AND the
  `immunization` entities the app already extracts from the child's own
  vaccination card do not show it. `administered` carries those names.
* **The calendar follows the country, not the interface language.** Spain
  and France differ at almost every age (meningococcus B at 2/4/12 months in
  Spain, 3/5/12 in France; ACWY at 12 years in Spain, 6 and 12 months in
  France), so answering a French parent from the Spanish calendar is simply
  the wrong answer.

Optional doses (the birth hepatitis B dose, which Spain gives only to babies
of HBsAg-positive mothers; rotavirus, whose number of doses depends on the
product) are never reported as overdue: `routine: false` in the data files.
"""
from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Iterable

_DATA = Path(__file__).parent / "data"

#: The calendars that exist. A locale is not a country, but until Profile
#: carries one it is the only signal the agent has.
SUPPORTED_COUNTRIES = ("ES", "FR")
DEFAULT_COUNTRY = "ES"
_LOCALE_COUNTRY = {"es": "ES", "fr": "FR", "en": "ES"}

#: How far ahead "próximas vacunas" looks, in months.
UPCOMING_WINDOW_MONTHS = 2


@lru_cache(maxsize=1)
def _growth() -> dict:
    return json.loads((_DATA / "who_growth.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=len(SUPPORTED_COUNTRIES))
def _calendar(country: str) -> dict:
    path = _DATA / f"vaccines_{country.lower()}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def country_for_locale(locale: str | None) -> str:
    return _LOCALE_COUNTRY.get((locale or "").lower(), DEFAULT_COUNTRY)


def resolve_country(country: str | None, locale: str | None = None) -> str:
    if country and country.upper() in SUPPORTED_COUNTRIES:
        return country.upper()
    return country_for_locale(locale)


def calendar_meta(country: str) -> dict:
    """Which calendar was used, so the answer can name it."""
    return _calendar(resolve_country(country)).get("_meta", {})


# maps a percentile band edge to its numeric percentile
_BANDS = [("p3", 3), ("p15", 15), ("p50", 50), ("p85", 85), ("p97", 97)]

#: What `growth_percentile` returns outside the table's outer lines. The table
#: stops at P3 and P97, so beyond them the honest answer is "below 3" or "above
#: 97", not a number: a 1,9 kg newborn used to read "percentil 3", the same as a
#: baby sitting on the line. Never print these: `percentile_label` words them.
BELOW_P3 = 2
ABOVE_P97 = 98
#: WHO's month (Child Growth Standards, 2006): 30.4375 days.
DAYS_PER_MONTH = 30.4375


def months_between(born: date, day: date) -> float:
    """Age on `day` in WHO months, with its fraction."""
    return (day - born).days / DAYS_PER_MONTH


#: WHO's line between preterm and term, and the length of a pregnancy the
#: correction counts from.
PRETERM_BEFORE_WEEKS = 37
TERM_WEEKS = 40
#: Until this age by the calendar a preterm baby is read at her corrected age.
CORRECT_UNTIL_MONTHS = 24
#: The note kinds that are growth, and the WHO table each one is read against.
GROWTH_METRIC = {"weight": "weight", "length": "height", "head": "head"}


@dataclass(frozen=True)
class GrowthAge:
    """The age a WHO table is read at, and whether prematurity was taken off."""

    months: float
    corrected: bool


def growth_age(born: date, day: date, gestational_weeks: int | None) -> GrowthAge | None:
    """Her age on `day` as the growth tables take it, or None when they cannot.

    Born before 37 weeks, a baby is compared with children of her corrected age
    (counted from the day she was due, at 40 weeks) until she is two. Read at
    her calendar age a healthy 32-weeker sits under the lowest line for months:
    eight weeks of growth she was never given, shown to her mother as "<3".
    The answer that uses this says the age is corrected (`corrected`).

    None before she was born, and for a preterm baby before the day she was
    due: WHO's standards start at term, and what describes her until then are
    other charts (Fenton, INTERGROWTH-21st) that this code does not hold. No
    percentile is the honest answer there, not the newborn row.

    Only growth. Every clinical rule (the fever of an under-3-months, the
    vaccine calendar) keeps her calendar age: `ProfileFacts.age_months`.
    """
    days = (day - born).days
    if days < 0:
        return None
    age = days / DAYS_PER_MONTH
    if (gestational_weeks is None or gestational_weeks >= PRETERM_BEFORE_WEEKS
            or age >= CORRECT_UNTIL_MONTHS):
        return GrowthAge(age, False)
    since_due = days - (TERM_WEEKS - gestational_weeks) * 7
    if since_due < 0:
        return None
    return GrowthAge(since_due / DAYS_PER_MONTH, True)


def percentile_label(p: int) -> str:
    """A percentile as it is said: 50, or <3 and >97 outside the table."""
    if p <= BELOW_P3:
        return "<3"
    if p >= ABOVE_P97:
        return ">97"
    return str(p)


def _edges_at(table: list[dict], age_months: float) -> list[tuple[float, int]] | None:
    """The five lines of the table at an exact age, or None outside 0-24 months.

    Between two monthly rows each line is interpolated by age. Until 2026-12-14
    the row was the month already completed: at 29 days a baby was read against
    the newborn row, so a girl who had gained 100 g in her first month went
    "from percentile 50 to 57" on the 29th day and to 6 on the 30th. A baby not
    gaining read as climbing. WHO's lines are smooth curves, and a straight line
    between two of its monthly points is off by far less than a whole month.
    """
    rows = {r["age_months"]: r for r in table}
    if age_months < 0:
        return None
    lo = int(age_months)
    low = rows.get(lo)
    if low is None:
        return None
    frac = age_months - lo
    if frac <= 0:
        return [(low[k], p) for k, p in _BANDS]
    high = rows.get(lo + 1)
    if high is None:
        # The days after the last row (24 months and a few days): that row, as
        # before. There is no next line to lean towards.
        return [(low[k], p) for k, p in _BANDS]
    return [(low[k] + frac * (high[k] - low[k]), p) for k, p in _BANDS]


def growth_percentile(*, metric: str, value: float, age_months: float, sex: str) -> int | None:
    """WHO percentile of a measurement at an age in months (a fraction is fine).

    3 to 97 on or between the table's lines, BELOW_P3 or ABOVE_P97 outside them,
    None when the table has no answer (unknown metric or sex, age outside 0-24).
    """
    table = _growth().get(metric, {}).get(sex)
    if not table:
        return None
    edges = _edges_at(table, float(age_months))
    if edges is None:
        return None
    if value < edges[0][0]:
        return BELOW_P3
    if value > edges[-1][0]:
        return ABOVE_P97
    # piecewise-linear interpolation across the known band edges
    for (v_lo, p_lo), (v_hi, p_hi) in zip(edges, edges[1:]):
        if v_lo <= value <= v_hi:
            frac = (value - v_lo) / (v_hi - v_lo) if v_hi != v_lo else 0.0
            return round(p_lo + frac * (p_hi - p_lo))
    return None


def _normalize(text: str) -> str:
    folded = unicodedata.normalize("NFD", text or "")
    folded = "".join(c for c in folded if unicodedata.category(c) != "Mn")
    return " ".join(folded.lower().split())


def doses_recorded(
    administered: Iterable[str] | None, calendar: dict
) -> dict[str, int]:
    """How many doses of each vaccine group the child's record shows.

    `administered` is the free text of the child's `immunization` entities,
    as extracted from the vaccination card ("Hexavalente 2ª dosis",
    "Prevenar 13", "Bexsero"). Matching is by alias substring on an
    accent-folded string, and the count per group is what decides whether
    dose 3 is covered, so three "Infanrix hexa" lines cover doses 1 to 3.

    Deliberately generous: a missed match marks a given dose as pending,
    which costs a parent a glance at the card. The opposite mistake, calling
    a missing dose "done", is the one that matters.
    """
    counts: dict[str, int] = {}
    if not administered:
        return counts
    groups: dict[str, list[str]] = {}
    for entry in calendar.get("vaccines", []):
        groups.setdefault(entry["group"], [])
        for alias in entry.get("match", []):
            groups[entry["group"]].append(_normalize(alias))
    for raw in administered:
        text = _normalize(raw)
        if not text:
            continue
        for group, aliases in groups.items():
            if any(alias and alias in text for alias in aliases):
                counts[group] = counts.get(group, 0) + 1
    return counts


@dataclass(frozen=True)
class VaccineStatus:
    name: str
    due_month: int
    dose: int
    #: "due" = due now or within the window; "overdue" = past due with no record.
    status: str
    note: str | None = None

    @property
    def overdue(self) -> bool:
        return self.status == "overdue"

    def as_dict(self) -> dict:
        out = {
            "name": self.name,
            "due_month": self.due_month,
            "dose": self.dose,
            "status": self.status,
            "overdue": self.overdue,
        }
        if self.note:
            out["note"] = self.note
        return out


def vaccine_status(
    *,
    age_months: int,
    country: str | None = None,
    locale: str | None = None,
    administered: Iterable[str] | None = None,
) -> list[VaccineStatus]:
    """Doses due soon, plus doses genuinely missing from the record."""
    resolved = resolve_country(country, locale)
    calendar = _calendar(resolved)
    recorded = doses_recorded(administered, calendar)
    seen: dict[str, int] = {}
    out: list[VaccineStatus] = []
    for entry in calendar.get("vaccines", []):
        group = entry["group"]
        seen[group] = seen.get(group, 0) + 1
        covered = recorded.get(group, 0) >= entry["dose"]
        due = entry["due_month"]
        if covered:
            continue
        if age_months <= due <= age_months + UPCOMING_WINDOW_MONTHS:
            out.append(VaccineStatus(entry["name"], due, entry["dose"], "due", entry.get("note")))
        elif due < age_months and entry.get("routine", True):
            out.append(VaccineStatus(entry["name"], due, entry["dose"], "overdue", entry.get("note")))
    return out


def due_vaccines(
    *,
    age_months: int,
    country: str | None = None,
    locale: str | None = None,
    administered: Iterable[str] | None = None,
) -> list[dict]:
    """`vaccine_status` as plain dicts, the shape the agent tool renders."""
    return [
        s.as_dict()
        for s in vaccine_status(
            age_months=age_months, country=country, locale=locale, administered=administered
        )
    ]
