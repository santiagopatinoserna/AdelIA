"""The lists behind Día a día: CDC's milestones and ideas, in three languages.

`adelia/agent/data/milestones_cdc.json` is built from CDC's pages by
`scripts/build_milestones.py` and never typed by hand. These pin what the page
relies on: every age and every line is there, in Spanish, English and French;
the ids are stable (they are stored in `observations.code`); a re-build that
loses a line is seen; and nothing an idea says sends a mother in Spain to a US
phone number.
"""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

from adelia.services import daily

AGES = (2, 4, 6, 9, 12, 15, 18, 24)
AREAS = {"social", "language", "cognitive", "movement"}


def _builder():
    path = Path(__file__).resolve().parents[1] / "scripts" / "build_milestones.py"
    spec = importlib.util.spec_from_file_location("build_milestones", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_cdc_age_is_there_with_its_lines_and_ideas():
    ages = daily.catalogue()

    assert tuple(a["months"] for a in ages) == AGES
    # CDC's own counts on 2026-12-21. A different number is a page that changed
    # or a parser that lost a line: read the page before changing these.
    assert [len(a["milestones"]) for a in ages] == [11, 13, 12, 13, 10, 13, 15, 13]
    assert [len(a["tips"]) for a in ages] == [20, 19, 16, 23, 19, 23, 20, 20]


def test_every_line_has_its_three_languages_and_a_unique_id():
    entries = [e for a in daily.catalogue() for e in (*a["milestones"], *a["tips"])]
    ids = [e["id"] for e in entries]

    assert len(set(ids)) == len(ids) == 260
    for entry in entries:
        assert len(entry["id"]) <= 48, entry["id"]  # observations.code
        for lang in ("es", "en", "fr"):
            assert entry[lang].strip() and "<" not in entry[lang], (entry["id"], lang)
    assert {m["area"] for a in daily.catalogue() for m in a["milestones"]} == AREAS


def test_the_sentences_are_cdcs_own_words():
    assert daily.milestone_text("4.smiles_attention", "en") == (
        "Smiles on his own to get your attention")
    assert daily.milestone_text("4.smiles_attention", "es") == (
        "Sonríe solito para llamar su atención")
    assert daily.milestone_text("18.walks_without", "es") == (
        "Camina sin agarrarse de alguien o a algo")
    # An unknown locale reads Spanish, as everywhere else; an unknown id, nothing.
    assert daily.milestone_text("4.smiles_attention", "de") == (
        "Sonríe solito para llamar su atención")
    assert daily.milestone_text("4.no_such_line", "es") is None


def test_french_is_addressed_as_tu_and_typeset():
    french = [e["fr"] for a in daily.catalogue() for e in (*a["milestones"], *a["tips"])]

    # «ton bébé», never «votre bébé»: the French app says tu (ADELIA_SIMPLE, 3).
    assert not [s for s in french if re.search(r"\b(votre|vos) (bébé|enfant)", s)]
    # No-break spaces inside the guillemets, as the catalog has them.
    assert not [s for s in french if "« " in s or " »" in s]


def test_no_idea_shown_carries_a_us_phone_number_or_ounces():
    shown = [t for a in daily.catalogue() for t in a["tips"]
             if t["id"] not in daily.SKIPPED_IDEAS]

    assert daily.SKIPPED_IDEAS <= {t["id"] for a in daily.catalogue() for t in a["tips"]}
    for idea in shown:
        both = f"{idea['en']} {idea['es']}"
        assert not re.search(r"\d{3}-\d{3}-\d{4}|\bounces?\b|\bonzas?\b", both), idea["id"]
    # Every age still has plenty to rotate through.
    for age in daily.catalogue():
        assert len([t for t in age["tips"] if t["id"] not in daily.SKIPPED_IDEAS]) >= 14


# --- the builder ----------------------------------------------------------------------

PAGE_EN = """
<h2>What most babies do by 9 months</h2>
<h3>Social</h3><ul><li><a href="#is_shy" data-x="1">Is shy</a></li></ul>
<h3>Language</h3><ul><li><a href="#lifts_arms">Lifts arms</a></li></ul>
<h3>Cognitive</h3><ul><li>Looks at your face</li></ul>
<h3>Movement</h3><ul><li><a href="#moves_things">Moves things</a></li>
<li><a href="#sits_without">Sits&nbsp;without support</a></li></ul>
<h2>Tips and activities</h2><h3>What you can do</h3><ul><li>Talk to her.</li><li>Sing.</li></ul>
<h2>On This Page</h2><ul><li>Not an idea</li></ul>
"""
PAGE_ES = """
<h2>Lo que la mayor&iacute;a de los beb&eacute;s hacen a esta edad:</h2>
<h3>Social</h3><ul><li><a href="#es_timido">Es t&iacute;mido</a></li></ul>
<h3>Habla</h3><ul><li><a href="#lifts_arms">Levanta los brazos</a></li></ul>
<h3>Cognitiva</h3><ul><li>Lo mira a la cara</li></ul>
<h3>Motora</h3><ul><li><a href="#sits_without">Se sienta sin apoyo</a></li>
<li><a href="#moves_things">Pasa objetos</a></li></ul>
<h2>Consejos y actividades</h2><ul><li>H&aacute;blele.</li><li>C&aacute;ntele.</li></ul>
<h2>En esta p&aacute;gina</h2><ul><li>No es una idea</li></ul>
"""


def test_the_builder_pairs_the_two_languages_by_anchor_then_by_area(capsys):
    build = _builder()
    en, tips_en = build.parse(PAGE_EN)
    es, tips_es = build.parse(PAGE_ES)

    assert tips_en == ["Talk to her.", "Sing."] and tips_es == ["Háblele.", "Cántele."]
    assert en[-1] == ("movement", "sits_without", "Sits without support")
    paired = build._pair("9-months", en, es)
    # English order and anchors; Spanish found by anchor where the page swaps two
    # lines, and by what is left in the area where its anchor has another name
    # or there is none.
    assert paired == [
        ("social", "is_shy", "Is shy", "Es tímido"),
        ("language", "lifts_arms", "Lifts arms", "Levanta los brazos"),
        ("cognitive", "looks_at_your_face", "Looks at your face", "Lo mira a la cara"),
        ("movement", "moves_things", "Moves things", "Pasa objetos"),
        ("movement", "sits_without", "Sits without support", "Se sienta sin apoyo"),
    ]
    assert "check it" in capsys.readouterr().err


def test_the_builder_stops_when_it_cannot_tell_which_sentence_is_which():
    build = _builder()
    en = [("social", "a", "One"), ("social", "b", "Two")]
    es = [("social", "x", "Uno"), ("social", "y", "Dos")]

    with pytest.raises(SystemExit, match="cannot pair"):
        build._pair("4-months", en, es)
