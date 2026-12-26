"""Build `adelia/agent/data/milestones_cdc.json` from saved CDC pages.

Día a día (docs/specs/DIA_A_DIA.md) lists what most children do by each age and
one idea a day. Both are CDC's «Learn the Signs. Act Early.» pages, word for
word, in English and in CDC's own Spanish: a work of the US government, in the
public domain. They are copied by this script and never typed by hand, so a
milestone in the app is the sentence CDC published and not a paraphrase of it.

cdc.gov answers 403 to anything that is not a browser, so the pages come from
the Wayback Machine's unmodified copies:

    for each slug in SLUGS, and for "" and "es/":
      curl -L -o <dir>/<en|es>_<slug>.html \
        "https://web.archive.org/web/2026id_/https://www.cdc.gov/act-early/<es/>milestones/<slug>.html"

    python scripts/build_milestones.py <dir>

A milestone's id is its age and the anchor CDC gives it on the page, which is
the same in both languages («4.smiles_attention»). The ideas have no anchor:
they are numbered in page order, and the script stops if the two languages do
not list the same number of them. The French text is AdelIA's translation and
lives apart, in `milestones_cdc_fr.json`, so nobody takes it for CDC's.
"""
from __future__ import annotations

import gzip
import html
import json
import re
import sys
from pathlib import Path

SLUGS = {"2-months": 2, "4-months": 4, "6-months": 6, "9-months": 9, "1-year": 12,
         "15-months": 15, "18-months": 18, "2-years": 24}
#: CDC's four areas, in the order every page lists them.
AREAS = ("social", "language", "cognitive", "movement")
PAGE = {"en": "https://www.cdc.gov/act-early/milestones/{slug}.html",
        "es": "https://www.cdc.gov/act-early/es/milestones/{slug}.html"}
OUT = Path(__file__).resolve().parents[1] / "adelia/agent/data/milestones_cdc.json"

_H2 = re.compile(r"<h2[^>]*>(.*?)</h2>", re.S)
_H3_OR_LI = re.compile(r"<h3[^>]*>(.*?)</h3>|<li[^>]*>(.*?)</li>", re.S)
_ANCHOR = re.compile(r'<a\s+href="#([a-z0-9_\-]+)"', re.I)
_TAG = re.compile(r"<[^>]+>")


def _read(path: Path) -> str:
    raw = path.read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return raw.decode("utf-8")


def _text(fragment: str) -> str:
    # NBSP and friends become plain spaces; curly quotes stay as CDC wrote them.
    return " ".join(html.unescape(_TAG.sub("", fragment)).replace("\u00a0", " ").split())


def _sections(page: str) -> list[tuple[str, str]]:
    """(h2 title, the HTML up to the next h2), in page order."""
    marks = list(_H2.finditer(page))
    return [(_text(m.group(1)), page[m.end():(marks[i + 1].start() if i + 1 < len(marks)
                                              else len(page))])
            for i, m in enumerate(marks)]


def parse(page: str) -> tuple[list[tuple[str, str, str]], list[str]]:
    """The milestones as (area, anchor, text) and the ideas, both in page order."""
    sections = _sections(page)
    # The two sections are found by what they hold, not by a title that differs
    # by language and by age: the milestones are the list items that open a
    # photo (an in-page anchor), the ideas the last section before the page's
    # own navigation.
    milestones: list[tuple[str, str, str]] = []
    tips: list[str] = []
    for title, body in sections:
        linked = [m for m in _H3_OR_LI.finditer(body) if m.group(2) and _ANCHOR.search(m.group(2))]
        if linked and not milestones:
            area = -1
            for m in _H3_OR_LI.finditer(body):
                if m.group(1) is not None:
                    area += 1
                    continue
                # One milestone has no photo and so no anchor (2 years, «looks at
                # your face to see how to react in a new situation»): it is named
                # after its English words, and `_pair` finds its Spanish sentence
                # as the one left over in its area.
                anchor = _ANCHOR.search(m.group(2))
                text = _text(m.group(2))
                key = (anchor.group(1).lower() if anchor
                       else "_".join(re.findall(r"[a-z]+", text.lower())[:4]))
                milestones.append((AREAS[area], key, text))
        elif re.match(r"(Tips and activities|Consejos y actividades)", title, re.I):
            tips = [_text(m.group(2)) for m in _H3_OR_LI.finditer(body) if m.group(2)]
    return milestones, tips


def _pair(slug: str, en: list[tuple[str, str, str]],
          es: list[tuple[str, str, str]]) -> list[tuple[str, str, str, str]]:
    """Each English milestone with its Spanish sentence: (area, anchor, en, es).

    By anchor, in the English order: the 9-month page lists «sits without
    support» and «moves things from one hand to the other» the other way round
    in Spanish. Where the Spanish page named the anchor in Spanish (6 months,
    `laughs_id` and `serie_id`), the one sentence left over in that area is its
    pair, and the script says so; two left over in one area is a page it does
    not understand, and it stops.
    """
    spanish = {(area, key): text for area, key, text in es}
    paired, loose = [], []
    for area, key, text in en:
        if (area, key) in spanish:
            paired.append((area, key, text, spanish.pop((area, key))))
        else:
            paired.append((area, key, text, ""))
            loose.append(len(paired) - 1)
    for index in loose:
        area, key, text, _ = paired[index]
        left = [k for k in spanish if k[0] == area]
        if len(left) != 1:
            raise SystemExit(f"{slug}: cannot pair «{text}» ({key}) with a Spanish sentence")
        other = spanish.pop(left[0])
        print(f"{slug}: paired by area, check it: «{text}» = «{other}»", file=sys.stderr)
        paired[index] = (area, key, text, other)
    if spanish:
        raise SystemExit(f"{slug}: Spanish milestones with no English pair: {sorted(spanish)}")
    return paired


def build(directory: Path) -> dict:
    ages = []
    for slug, months in SLUGS.items():
        parsed = {lang: parse(_read(directory / f"{lang}_{slug}.html")) for lang in ("en", "es")}
        (m_en, t_en), (m_es, t_es) = parsed["en"], parsed["es"]
        if len(t_en) != len(t_es) or not t_en:
            raise SystemExit(f"{slug}: {len(t_en)} ideas in English, {len(t_es)} in Spanish")
        if len({k for _, k, _ in m_en}) != len(m_en):
            raise SystemExit(f"{slug}: an anchor is used twice")
        ages.append({
            "months": months,
            "url": {lang: PAGE[lang].format(slug=slug) for lang in ("en", "es")},
            "milestones": [
                {"id": f"{months}.{key}", "area": area, "en": en, "es": es}
                for area, key, en, es in _pair(slug, m_en, m_es)
            ],
            "tips": [
                {"id": f"{months}.tip{n:02d}", "en": en, "es": es}
                for n, (en, es) in enumerate(zip(t_en, t_es, strict=True), start=1)
            ],
        })
    return {
        "_meta": {
            "source": "CDC, Learn the Signs. Act Early. / Aprenda los signos. Reaccione pronto.",
            "license": "Public domain (work of the US government). Not an endorsement by CDC.",
            "what": "Milestones are things most children (75% or more) can do by each age.",
            "built_by": "apps/api/scripts/build_milestones.py",
        },
        "ages": ages,
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    data = build(Path(sys.argv[1]))
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for age in data["ages"]:
        print(age["months"], len(age["milestones"]), "milestones,", len(age["tips"]), "ideas")
