"""Overlap resolution: turn the raw output of all recognizers into non-overlapping spans."""

import re
from bisect import bisect_left
from collections.abc import Iterable

from shoji.detect.entity import Entity, EntityType


def _priority(e: Entity) -> tuple:
    # Longer span first, then higher score. The rest only makes the result deterministic
    # (independent of recognizer order): earlier start, then type and recognizer by name.
    return (-e.length, -e.score, e.start, e.type, e.recognizer)


def resolve(entities: Iterable[Entity]) -> list[Entity]:
    """Keep a maximal set of non-overlapping entities, sorted by start offset.

    Entities are taken greedily in priority order (see ``_priority``); one that overlaps an
    already kept entity is dropped. Spans that merely touch (``a.end == b.start``) do not
    overlap. Identical spans from different recognizers collapse to the best-scoring one.
    """
    kept: list[Entity] = []  # non-overlapping, so sorted by start is also sorted by end
    starts: list[int] = []
    for e in sorted(entities, key=_priority):
        i = bisect_left(starts, e.start)
        if i > 0 and kept[i - 1].end > e.start:
            continue
        if i < len(kept) and kept[i].start < e.end:
            continue
        kept.insert(i, e)
        starts.insert(i, e.start)
    return kept


# Rule types that can be part of a postal address block: a phone, or the PIN-anchored
# rule's own (shorter) address. An ID (Aadhaar, PAN, a card, an email, ...) never is: in
# the evaluation the model labelled "Aadhaar 6963 9432 9093" an ADDRESS, and swallowing it
# turned a correct AADHAAR into a wrong ADDRESS.
_ADDRESS_PARTS = frozenset({EntityType.PHONE, EntityType.ADDRESS})

# Characters trimmed off the ends of a model span after a rule span is cut out of it.
_CUT_EDGE = re.compile(r"^[\s,;:\-–/|()\[\]]+|[\s,;:\-–/|()\[\]]+$")
_HAS_WORD = re.compile(r"\w")
_DIGIT = re.compile(r"\d")


def merge(text: str, rules: Iterable[Entity], learned: Iterable[Entity]) -> list[Entity]:
    """Combine rule and model detections into non-overlapping spans, sorted by start.

    Each group is first resolved on its own (see ``resolve``). Then, where they overlap:

    - A model ``ADDRESS`` that fully contains every rule span it touches, all of them
      phones or rule addresses, and has more in it than those spans, is kept whole and
      those rule spans are dropped: a phone inside an address is redacted (and restored) as
      part of the address.
    - Otherwise the rule span wins. The model span is cut around it, and each leftover
      piece with a letter or digit in it is kept, so "Rahul rahul@x.in" still hides
      "Rahul" while the email stays an ``EMAIL``. A leftover ``ADDRESS`` piece needs a
      digit or at least two words: "Aadhaar" cut from "Aadhaar 6963 9432 9093" is a label,
      not an address.
    """
    kept_rules = resolve(rules)
    out: list[Entity] = []
    swallowed: set[int] = set()
    for m in resolve(learned):
        hits = [i for i, r in enumerate(kept_rules) if r.overlaps(m)]
        if not hits:
            out.append(m)
            continue
        rest = _cut(text, m, [kept_rules[i] for i in hits])
        if (
            m.type == EntityType.ADDRESS
            and rest  # more than the rule spans: a phone the model calls an address stays a phone
            and all(
                kept_rules[i].type in _ADDRESS_PARTS
                and m.start <= kept_rules[i].start
                and kept_rules[i].end <= m.end
                for i in hits
            )
        ):
            out.append(m)
            swallowed.update(hits)
            continue
        if m.type == EntityType.ADDRESS:
            rest = [p for p in rest if _DIGIT.search(p.text) or len(p.text.split()) >= 2]
        out.extend(rest)
    out.extend(r for i, r in enumerate(kept_rules) if i not in swallowed)
    return sorted(out, key=lambda e: e.start)


def _cut(text: str, m: Entity, rules: list[Entity]) -> list[Entity]:
    """The parts of ``m`` outside every span in ``rules``, edges trimmed."""
    pieces: list[Entity] = []
    pos = m.start
    for r in sorted(rules, key=lambda r: r.start) + [None]:
        stop = m.end if r is None else max(pos, min(r.start, m.end))
        piece = text[pos:stop]
        match = _CUT_EDGE.sub("", piece)
        if match and _HAS_WORD.search(match):
            start = pos + piece.index(match)
            pieces.append(Entity(m.type, start, start + len(match), match, m.score, m.recognizer))
        if r is not None:
            pos = max(pos, r.end)
    return pieces
