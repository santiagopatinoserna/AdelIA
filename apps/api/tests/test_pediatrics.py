import json
from datetime import date
from pathlib import Path
from statistics import NormalDist

import pytest

from adelia.agent.pediatrics import (
    ABOVE_P97,
    BELOW_P3,
    DAYS_PER_MONTH,
    SUPPORTED_COUNTRIES,
    calendar_meta,
    doses_recorded,
    due_vaccines,
    growth_age,
    growth_percentile,
    months_between,
    percentile_label,
    resolve_country,
    vaccine_status,
)

_TABLES = Path(__file__).resolve().parents[1] / "adelia" / "agent" / "data"
#: The monthly lines WHO prints, and the L, M and S of each day the code reads.
DATA = _TABLES / "who_growth.json"
LMS = _TABLES / "who_growth_lms.json"



def test_percentile_midpoint_is_around_50():
    # value equal to the P50 row for that age/sex → ~50th percentile
    p = growth_percentile(metric="weight", value=5.6, age_months=2, sex="M")
    assert p is not None and 40 <= p <= 60


def test_percentile_out_of_table_returns_none():
    assert growth_percentile(metric="weight", value=5.0, age_months=999, sex="M") is None


def test_the_growth_table_is_whos_month_by_month_from_birth_to_two_years():
    """Until 2026-11-25 the table held six months for boys and four for girls, and
    several P3/P85/P97 were the ±2 SD and +1 SD values of WHO's z-score tables
    (boys at birth: 4.4 kg is +2 SD, P97 is 4.3). Most weighings got no percentile
    and the rest a wrong edge. Now: WHO's percentile tables, every month 0-24
    (weight tab_wfa_*_p_0_5, length tab_lhfa_*_p_0_2), spot-checked here."""
    data = json.loads((Path(__file__).parents[1] / "adelia" / "agent" / "data"
                       / "who_growth.json").read_text(encoding="utf-8"))
    for metric in ("weight", "height"):
        for sex in ("M", "F"):
            rows = data[metric][sex]
            assert [r["age_months"] for r in rows] == list(range(25)), (metric, sex)
            assert all(r["p3"] < r["p15"] < r["p50"] < r["p85"] < r["p97"] for r in rows)
    assert data["weight"]["M"][0] == {
        "age_months": 0, "p3": 2.5, "p15": 2.9, "p50": 3.3, "p85": 3.9, "p97": 4.3}
    assert data["weight"]["F"][4] == {
        "age_months": 4, "p3": 5.1, "p15": 5.6, "p50": 6.4, "p85": 7.3, "p97": 8.1}
    assert data["height"]["M"][12]["p50"] == 75.7
    assert data["height"]["F"][24]["p50"] == 86.4  # length lying down, as until 2 years
    # Every month now has an answer. 49 and not 50 since 2026-12-15: WHO's median
    # at four months is 6,42 kg, and the 6,4 above is its printed, rounded line.
    assert growth_percentile(metric="weight", value=6.4, age_months=4, sex="F") == 49


def test_every_line_of_the_growth_table_rises_with_age():
    """96 of the 100 rows were checked only inside themselves (P3 < P15 < ...). A
    typo in one cell (5.1 for 6.1) passes that and bends one line downwards."""
    data = json.loads((Path(__file__).parents[1] / "adelia" / "agent" / "data"
                       / "who_growth.json").read_text(encoding="utf-8"))
    for metric in (m for m in data if not m.startswith("_")):
        for sex in ("M", "F"):
            rows = data[metric][sex]
            for key in ("p3", "p15", "p50", "p85", "p97"):
                values = [r[key] for r in rows]
                assert values == sorted(values) and len(set(values)) > 20, (metric, sex, key)


# The number is WHO's own (review of 2026-12-15): the LMS of each day, not a
# straight line between two months and five rounded lines.


@pytest.mark.parametrize("metric, sex, day, value, percentile", [
    # Copied by hand from WHO's percentile tables expanded by day
    # (wfa-, lhfa- and hcfa-{boys,girls}-percentiles-expanded-tables.xlsx): the
    # value they print under P3, P25... on that day of life.
    ("weight", "F", 0, 2.440, 3),
    ("weight", "F", 0, 3.232, 50),
    ("weight", "F", 0, 4.166, 97),
    ("weight", "F", 131, 6.052, 25),
    ("weight", "F", 131, 6.578, 50),
    ("weight", "M", 10, 3.088, 15),
    ("weight", "M", 10, 3.954, 75),   # 65 with the straight lines
    ("weight", "M", 740, 12.214, 50),  # 24 months and 10 days
    ("height", "F", 134, 61.433, 25),
    ("height", "F", 134, 65.173, 85),
    ("height", "M", 730, 83.887, 10),
    ("head", "M", 45, 36.322, 5),
    ("head", "M", 45, 39.745, 90),
    ("head", "F", 400, 46.133, 75),
])
def test_the_percentile_is_the_one_who_prints(metric, sex, day, value, percentile):
    assert growth_percentile(metric=metric, value=value, age_months=day / DAYS_PER_MONTH,
                             sex=sex) == percentile


def test_the_case_of_the_review_is_32():
    """A girl of 131 days and 6,2 kg: L=-0.0172, M=6.5777, S=0.12355 gives 31,6."""
    table = json.loads(LMS.read_text(encoding="utf-8"))
    assert table["weight"]["F"][131] == [-0.0172, 6.5777, 0.12355]
    assert growth_percentile(metric="weight", value=6.2, age_months=131 / DAYS_PER_MONTH,
                             sex="F") == 32


def test_the_daily_lms_draws_the_lines_who_prints_by_month():
    """Two publications of the same standard, read from different files: each of
    the 750 printed lines (25 months, 5 lines, 2 sexes, 3 measurements) comes out
    of the L, M and S of its day, to the rounding of the printed one. A shifted
    row, a swapped sex or a typo in either file breaks it."""
    lms = json.loads(LMS.read_text(encoding="utf-8"))
    printed = json.loads(DATA.read_text(encoding="utf-8"))
    normal, checked = NormalDist(), 0
    for metric in ("weight", "height", "head"):
        for sex in ("M", "F"):
            for row in printed[metric][sex]:
                skew, median, spread = lms[metric][sex][round(row["age_months"] * DAYS_PER_MONTH)]
                for line in ("p3", "p15", "p50", "p85", "p97"):
                    z = normal.inv_cdf(int(line[1:]) / 100)
                    value = median * (1 + skew * spread * z) ** (1 / skew)
                    assert value == pytest.approx(row[line], abs=0.1), (metric, sex, row, line)
                    checked += 1
    assert checked == 750


def test_the_lms_table_says_which_files_it_is():
    """The percentile tables of cdn.who.int, never the z-score ones: in 2026-11 the
    table held ±2 SD values read as P3 and P97."""
    files = json.loads(LMS.read_text(encoding="utf-8"))["_source"]["files"]
    assert sorted(files) == ["head.F", "head.M", "height.F", "height.M", "weight.F", "weight.M"]
    for name, file in files.items():
        assert file["url"].startswith("https://cdn.who.int/"), name
        assert "-percentiles-expanded-tables.xlsx" in file["url"] and len(file["sha256"]) == 64


def test_after_two_years_each_day_reads_its_own_row_or_none():
    """The row of 24 months used to answer until the day she was 25 months old."""
    at = {m: growth_percentile(metric="weight", value=11.5, age_months=m, sex="F")
          for m in (24, 24.9, 25)}
    assert at[24] > at[24.9] and at[25] is None
    # Her length lying down ends on day 730: from there WHO measures them standing.
    assert growth_percentile(metric="height", value=86.4, age_months=24, sex="F") == 50
    assert growth_percentile(metric="height", value=86.4, age_months=24.1, sex="F") is None


def test_the_percentile_is_read_at_her_exact_age_not_at_the_month_she_completed():
    """A girl born at 3,2 kg who weighs 3,3 kg at 29 days. Read against the row of
    the month she had completed (0), 3,3 kg was "percentile 57", up from 50 at
    birth; a day later, against row 1, it was 6. A baby who is not gaining must
    not read as climbing: the lines are followed between the two rows."""
    at_birth = growth_percentile(metric="weight", value=3.2, age_months=0, sex="F")
    at_29_days = growth_percentile(metric="weight", value=3.3, age_months=29 / 30.4375, sex="F")
    at_one_month = growth_percentile(metric="weight", value=3.3, age_months=1, sex="F")
    assert at_birth == 47  # WHO's, since 2026-12-15 (50 is its rounded 3,2 kg line)
    assert at_29_days < 15 and abs(at_29_days - at_one_month) <= 1
    # Halfway through the month she is read on her day: day 15, whose median is
    # 3,61 kg. Half way between the two monthly medians is 3,7, a line WHO does
    # not draw: babies lose weight in their first days.
    assert growth_percentile(metric="weight", value=3.606, age_months=0.5, sex="F") == 50
    # A few days past the 24 months read their own day; a month past, nothing.
    assert growth_percentile(metric="weight", value=12.2, age_months=24.3, sex="M") == 50
    assert growth_percentile(metric="weight", value=12.2, age_months=25, sex="M") is None
    assert growth_percentile(metric="weight", value=3.3, age_months=-0.1, sex="M") is None


def test_outside_the_tables_lines_it_says_below_or_above_never_3_or_97():
    """1,9 kg at birth is under P3 (2,4 for girls), not "percentile 3": the clamp
    made a baby off the chart read like one sitting on its lowest line."""
    below = growth_percentile(metric="weight", value=1.9, age_months=0, sex="F")
    above = growth_percentile(metric="weight", value=5.0, age_months=0, sex="F")
    assert (below, above) == (BELOW_P3, ABOVE_P97)
    assert (percentile_label(below), percentile_label(above)) == ("<3", ">97")
    # On the line is on the line, where WHO draws it: 2,440 and 4,166 kg. The 2,4
    # this test used is the same line rounded to 100 g, 40 g under it.
    assert growth_percentile(metric="weight", value=2.44, age_months=0, sex="F") == 3
    assert growth_percentile(metric="weight", value=4.166, age_months=0, sex="F") == 97
    assert growth_percentile(metric="weight", value=2.4, age_months=0, sex="F") == BELOW_P3
    assert percentile_label(3) == "3" and percentile_label(50) == "50"


def test_months_between_counts_whos_months():
    assert months_between(date(2026, 6, 14), date(2026, 6, 14)) == 0
    assert round(months_between(date(2026, 6, 14), date(2026, 7, 13)), 2) == 0.95
    # 31 December to 28 February is two months to her, not one completed month.
    assert round(months_between(date(2025, 12, 31), date(2026, 2, 28)), 1) == 1.9


def test_due_vaccines_returns_list():
    v = due_vaccines(age_months=2)
    assert isinstance(v, list) and all("name" in x and "due_month" in x for x in v)


# ---------------------------------------------------------------------------
# Vaccines (audit 3.9)
#
# The v0.1 rule returned every dose the child had ever been old enough for
# and marked them all overdue: at 18 and 24 months, ten out of ten, hepatitis
# B at birth included. It never read the `immunization` entities the app
# extracts from the child's own card, and it only knew the Spanish calendar.
# ---------------------------------------------------------------------------
_DATA = Path(__file__).resolve().parents[1] / "adelia" / "agent" / "data"

# A fully vaccinated Spanish 18-month-old, written the way a vaccination card
# reads: brand names, ordinals, accents and all.
FULLY_VACCINATED_ES = [
    "Hepatitis B", "Hexavalente 1ª dosis", "Hexavalente 2ª dosis", "Hexavalente 3ª dosis",
    "Prevenar 20 1ª", "Prevenar 20 2ª", "Prevenar 20 3ª",
    "Bexsero 1ª", "Bexsero 2ª", "Bexsero 3ª",
    "Meningococo C 1ª", "Meningococo C 2ª",
    "Triple vírica", "Varicela", "Rotateq 1", "Rotateq 2",
]


def test_a_well_vaccinated_18_month_old_has_nothing_overdue():
    """The acceptance criterion of item 3.9, verbatim."""
    statuses = vaccine_status(age_months=18, country="ES", administered=FULLY_VACCINATED_ES)
    assert [s for s in statuses if s.overdue] == []


@pytest.mark.parametrize("age", [2, 6, 12, 15, 18, 24])
def test_the_pending_window_never_looks_more_than_two_months_ahead(age):
    for s in vaccine_status(age_months=age, country="ES"):
        if s.status == "due":
            assert age <= s.due_month <= age + 2


def test_the_birth_hepatitis_b_dose_is_never_reported_overdue():
    """Spain gives it only to babies of HBsAg-positive mothers, so calling it
    overdue for everyone was a false alarm on every single child."""
    statuses = vaccine_status(age_months=18, country="ES")
    assert not any(s.overdue and "Hepatitis B" in s.name for s in statuses)


def test_missing_doses_are_still_reported():
    """Over-correcting would be just as bad: a child with nothing recorded
    must still be told what is missing."""
    statuses = vaccine_status(age_months=18, country="ES", administered=[])
    assert any(s.overdue for s in statuses)


def test_a_partial_record_covers_only_the_doses_it_shows():
    two_doses = ["Hexavalente 1ª", "Hexavalente 2ª"]
    statuses = vaccine_status(age_months=15, country="ES", administered=two_doses)
    hexa = [s for s in statuses if "Hexavalente" in s.name]
    assert [s.dose for s in hexa] == [3]


def test_doses_are_counted_per_group_not_per_string():
    calendar = json.loads((_DATA / "vaccines_es.json").read_text(encoding="utf-8"))
    counts = doses_recorded(["Infanrix hexa", "Vaxelis", "Hexavalente 3ª"], calendar)
    assert counts["hexavalente"] == 3


# --- the calendar follows the country, not the interface language ----------


def test_both_calendars_exist_and_declare_their_authority():
    for country in SUPPORTED_COUNTRIES:
        meta = calendar_meta(country)
        assert meta["country"] == country
        assert meta["calendar"] and meta["authority"] and meta["url"]


def test_france_and_spain_differ_where_the_calendars_differ():
    """Meningococcus B is 2/4/12 months in Spain and 3/5/12 in France, so
    answering a French parent from the Spanish calendar is the wrong answer."""
    def due_months(country, group_word):
        cal = json.loads((_DATA / f"vaccines_{country.lower()}.json").read_text(encoding="utf-8"))
        return [v["due_month"] for v in cal["vaccines"] if group_word in v["group"]]

    assert due_months("ES", "meningococo_b") == [2, 4, 12]
    assert due_months("FR", "meningocoque_b") == [3, 5, 12]


def test_country_falls_back_to_the_locale_then_to_spain():
    assert resolve_country("FR") == "FR"
    assert resolve_country(None, "fr") == "FR"
    assert resolve_country(None, "es") == "ES"
    assert resolve_country("XX", None) == "ES"


def test_every_calendar_entry_can_be_matched_back_from_its_own_name():
    """A vaccine whose own name does not match its alias list can never be
    ticked off a card, so it would be reported overdue forever."""
    for country in SUPPORTED_COUNTRIES:
        cal = json.loads((_DATA / f"vaccines_{country.lower()}.json").read_text(encoding="utf-8"))
        for entry in cal["vaccines"]:
            counts = doses_recorded([entry["name"]], cal)
            assert counts.get(entry["group"], 0) >= 1, f"{country}: {entry['name']}"


# --- head circumference and the corrected age (2026-12-14) ---------------------
# docs/specs/ADELIA_SIMPLE.md, point 2: the record holds length and head
# circumference with their WHO percentile, and a baby born before 37 weeks is
# read at her corrected age until she is two.



def test_the_head_table_is_whos_percentile_table_for_both_sexes():
    """Head circumference for age, birth to 24 months, as WHO publishes it
    (tab_hcfa_boys_p_0_5.xlsx and the girls' file, percentile tables). Four
    values copied by hand from the sheets pin the transcription; the rest is
    shape: 25 monthly rows, five lines that rise across and down."""
    growth = json.loads(DATA.read_text(encoding="utf-8"))
    head = growth["head"]
    assert "tab_hcfa_boys_p_0_5.xlsx" in growth["_source"]["head"]
    assert "tab_hcfa_girls_p_0_5.xlsx" in growth["_source"]["head"]
    assert [r["age_months"] for r in head["M"]] == list(range(25))
    assert [r["age_months"] for r in head["F"]] == list(range(25))
    assert head["M"][0] == {"age_months": 0, "p3": 32.1, "p15": 33.1, "p50": 34.5,
                            "p85": 35.8, "p97": 36.9}
    assert head["F"][24] == {"age_months": 24, "p3": 44.6, "p15": 45.7, "p50": 47.2,
                             "p85": 48.6, "p97": 49.8}
    assert head["F"][0]["p50"] == 33.9 and head["M"][12]["p50"] == 46.1
    for sex in ("M", "F"):
        rows = head[sex]
        for row in rows:
            assert row["p3"] < row["p15"] < row["p50"] < row["p85"] < row["p97"]
        for line in ("p3", "p15", "p50", "p85", "p97"):
            values = [r[line] for r in rows]
            assert values == sorted(values), f"{sex} {line} does not grow with age"


def test_a_head_circumference_has_its_percentile():
    # WHO's medians: 34,46 cm at birth for a boy, 47,18 at two years for a girl.
    assert growth_percentile(metric="head", value=34.5, age_months=0, sex="M") == 51
    assert growth_percentile(metric="head", value=47.2, age_months=24, sex="F") == 51
    assert growth_percentile(metric="head", value=30.0, age_months=0, sex="M") == BELOW_P3
    assert growth_percentile(metric="head", value=52.0, age_months=12, sex="F") == ABOVE_P97
    # Past the table (0 to 24 months) there is no answer, as for weight.
    assert growth_percentile(metric="head", value=49.0, age_months=30, sex="F") is None


BORN = date(2026, 7, 10)


@pytest.mark.parametrize("weeks", [None, 37, 40, 42])
def test_a_baby_born_at_term_is_read_at_her_calendar_age(weeks):
    age = growth_age(BORN, date(2026, 11, 21), weeks)
    assert age is not None and age.corrected is False
    assert age.months == months_between(BORN, date(2026, 11, 21))


def test_a_preterm_baby_is_read_from_the_day_she_was_due():
    """32 weeks: eight weeks early, so 56 days come off her age. 134 days old on
    21 November, she is compared with babies of 78 days."""
    age = growth_age(BORN, date(2026, 11, 21), 32)
    assert age is not None and age.corrected is True
    assert age.months == pytest.approx(78 / 30.4375)
    # One week short of term is still preterm: 36 weeks takes four weeks off.
    assert growth_age(BORN, date(2026, 11, 21), 36).months == pytest.approx(106 / 30.4375)


def test_before_the_day_she_was_due_there_is_no_who_age():
    """WHO's standards start at term. Her birth weight at 32 weeks is not "<3" of
    anything they measured, and the day she was due is the table's day zero."""
    assert growth_age(BORN, BORN, 32) is None
    assert growth_age(BORN, date(2026, 9, 3), 32) is None
    due = growth_age(BORN, date(2026, 9, 4), 32)
    assert due is not None and due.months == 0 and due.corrected is True
    # A day before she was born is no age at all, born early or not.
    assert growth_age(BORN, date(2026, 7, 9), None) is None


def test_the_correction_stops_at_two_years_by_the_calendar():
    last_corrected = growth_age(date(2024, 12, 20), date(2026, 12, 14), 30)
    assert last_corrected.corrected is True  # 724 days: not yet 24 months
    after = growth_age(date(2024, 12, 10), date(2026, 12, 14), 30)
    assert after.corrected is False
    assert after.months == months_between(date(2024, 12, 10), date(2026, 12, 14))
