"""A follow-up's own words, searched alone (settings.follow_up_own_search).

agent/conversation searches a follow-up with her words in the topic, one text, so
«¿y por la noche?» still finds the topic's guides. When what she asks now is a
subject of its own, the topic outweighs it. The battery with the real model of
2026-12-26 (build 20261226130733) handed the answering model four constipation
guides for «y si le doy zumo de pera», four fever guides for «tb tiene mocos, le
lavo la nariz?» and cow's milk at 12 months for «what about yogurt» at 9 months;
the corpus says no juice before 12 months (CDC, AAP), has the AEP's nasal washes
and gives yogurt from 9 months (AEP). The model refused all three, as it must
with what it was handed.

Her current message alone is one more text in the same embedding call and one
more evidence search, under the same cut-offs. Its new fragments go after the
main ones (whose [ev_N] numbers do not move), at most two, and only when the main
search found something: this never turns a refusal into an answer.
"""
from __future__ import annotations

from collections.abc import Sequence

from adelia.enrichment.evidence_retrieval import EvidenceMatch

#: What her words alone may add after the main fragments.
MAX_ADDED = 2


def _flat(text: str) -> str:
    return " ".join(text.lower().split())


def own_words(search_text: str | None, question: str) -> str | None:
    """Her current message, when the search text puts something before it.

    None for a first message (searched as she wrote it), for a button answer
    (her words first, then the corpus's hint) and when there is no resolved
    search text: her words were already searched alone, or nothing is known.
    """
    words = question.strip()
    if search_text is None or not words:
        return None
    if _flat(search_text).startswith(_flat(words)):
        return None
    return words


def add_own_fragments(
    main: Sequence[EvidenceMatch], extra: Sequence[EvidenceMatch], *, limit: int = MAX_ADDED
) -> list[EvidenceMatch]:
    """The main search, then up to `limit` new fragments of her words' search."""
    if not main:
        return []
    seen = {m.chunk_id for m in main}
    new: list[EvidenceMatch] = []
    for match in extra:
        if match.chunk_id in seen:
            continue
        seen.add(match.chunk_id)
        new.append(match)
    return [*main, *new[: max(limit, 0)]]


__all__ = ["MAX_ADDED", "add_own_fragments", "own_words"]
