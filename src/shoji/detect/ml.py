"""Named-entity recognition with a small model, for data that has no fixed format.

``NerRecognizer`` turns a model's predictions into ``Entity`` objects like any other
recognizer. The model sits behind a tiny backend interface, so tests use a fake and the real
model (GLiNER) is only imported, and downloaded, when it is first used. Nothing here imports
torch at module load: ``import shoji.detect`` stays fast and works without the ``[ml]`` extra.

Install the model dependencies with ``pip install -e ".[ml]"``.
"""

import re
import threading
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from shoji.detect.entity import Entity, EntityType
from shoji.detect.recognizer import Recognizer, Registry

# Chosen by eval/ner_models.py (results/ner_models.md): best exact F1 of the candidates, and
# per-type thresholds that maximise F2 (recall-weighted: a miss leaks data).
DEFAULT_MODEL = "urchade/gliner_multi_pii-v1"
DEFAULT_THRESHOLDS: dict[str, float] = {
    EntityType.PERSON: 0.2,
    EntityType.ADDRESS: 0.3,
    EntityType.ORG: 0.9,
}

# Natural-language labels the model is asked for, and the entity type each one becomes.
DEFAULT_LABELS: dict[str, str] = {
    "person": EntityType.PERSON,
    "address": EntityType.ADDRESS,
    "organization": EntityType.ORG,
}


@dataclass(frozen=True, slots=True)
class RawSpan:
    """One model prediction, with offsets into the text the backend was given."""

    start: int
    end: int
    label: str
    score: float


class NerBackend(Protocol):
    def predict(self, text: str, labels: Sequence[str], threshold: float) -> list[RawSpan]: ...


_WORD = re.compile(r"\S+")


def windows(text: str, max_words: int, overlap: int) -> Iterator[tuple[int, int]]:
    """Character ranges of overlapping windows of at most ``max_words`` words.

    Windows start and end on word boundaries, so no word is cut. Consecutive windows share
    ``overlap`` words, so an entity cut by one window's edge is whole in the next.
    """
    if not 0 <= overlap < max_words:
        raise ValueError("need 0 <= overlap < max_words")
    words = [m.span() for m in _WORD.finditer(text)]
    if not words:
        return
    i = 0
    while True:
        j = min(i + max_words, len(words))
        yield words[i][0], words[j - 1][1]
        if j == len(words):
            return
        i = j - overlap


class NerRecognizer(Recognizer):
    """Runs an NER backend over (windows of) the text and maps labels to entity types.

    ``thresholds`` is one score for every type, or a score per entity type; predictions
    below it are dropped. Each window is sent to the backend separately and offsets are
    mapped back to the full text, in code points like every other recognizer.

    Models tend to return an address as pieces ("Flat 12", "MG Road", "411001"). For the
    types in ``join_types``, neighbouring spans separated only by spaces, commas or hyphens
    are joined into one, scored by their lowest piece.

    An ``ADDRESS`` span needs a digit or a comma, after joining: a place name on its own
    ("New Delhi") is not an address.

    A ``PERSON`` span loses any honorific in front ("Shri", "Dr.") and any "-ji" or "sahab"
    after it, which are not personal data and would give "Shri Neha" and "Neha" different
    placeholders.

    A ``PERSON`` or ``ORG`` span that is only a role word ("name", "sender", "customer",
    "bank"), in any case, is dropped: such words refer to someone without identifying them,
    and the model tags them most often in instructions ("keep every name", "reply to its
    sender"). Only whole-span matches are dropped, so "Customer Neha" keeps "Neha" via the
    model and lowercase Hinglish names ("rahul ko bolo") are untouched.
    """

    learned = True

    def __init__(
        self,
        backend: NerBackend,
        labels: Mapping[str, str] = DEFAULT_LABELS,
        thresholds: float | Mapping[str, float] = DEFAULT_THRESHOLDS,
        max_words: int = 200,
        overlap: int = 40,
        join_types: frozenset[str] = frozenset({EntityType.ADDRESS}),
        name: str = "ner",
    ) -> None:
        self.backend = backend
        self.labels = dict(labels)
        self.name = name
        self.entity_types = frozenset(self.labels.values())
        if isinstance(thresholds, Mapping):
            self.thresholds = {t: float(thresholds.get(t, 0.5)) for t in self.entity_types}
        else:
            self.thresholds = dict.fromkeys(self.entity_types, float(thresholds))
        self.max_words = max_words
        self.overlap = overlap
        self.join_types = join_types

    def warm_up(self) -> None:
        warm_up = getattr(self.backend, "warm_up", None)
        if warm_up is not None:
            warm_up()

    def analyze(self, text: str) -> Iterator[Entity]:
        best: dict[tuple[str, int, int], float] = {}
        floor = min(self.thresholds.values())
        for w_start, w_end in windows(text, self.max_words, self.overlap):
            chunk = text[w_start:w_end]
            for raw in self.backend.predict(chunk, list(self.labels), floor):
                entity_type = self.labels.get(raw.label)
                if entity_type is None or raw.score < self.thresholds[entity_type]:
                    continue
                if not 0 <= raw.start < raw.end <= len(chunk):
                    raise ValueError(
                        f"backend returned span [{raw.start}, {raw.end}) outside its text"
                    )
                start, end = _strip(chunk, raw.start, raw.end)
                if entity_type == EntityType.PERSON:
                    start, end = _trim_titles(chunk, start, end)
                if start == end or _is_role_word(entity_type, chunk[start:end]):
                    continue
                key = (entity_type, w_start + start, w_start + end)
                best[key] = max(best.get(key, 0.0), raw.score)
        spans = sorted(best.items(), key=lambda kv: kv[0][1:])
        for entity_type, start, end, score in _join(text, spans, self.join_types):
            if entity_type == EntityType.ADDRESS and not _ADDRESS_SHAPE.search(text, start, end):
                continue
            yield Entity(entity_type, start, end, text[start:end], round(score, 4), self.name)


# A digit or a comma: "Kaloor Stadium, Kochi" and "Lane 5" can be addresses, a bare
# "New Delhi" or "T. Shetty" cannot (Stage 6: the model's ADDRESS false positives).
_ADDRESS_SHAPE = re.compile(r"[0-9०-९,]")


# Words that refer to a person or organisation without naming one (results/answer_quality:
# GLiNER tagged "name" and "sender" in the task instructions of 11 of 40 prompts).
_ROLE_WORDS: dict[str, frozenset[str]] = {
    EntityType.PERSON: frozenset(
        "name names sender recipient receiver customer customers client user users person "
        "people someone somebody anyone everyone sir madam maam ma'am friend caller owner "
        "member applicant beneficiary manager admin agent author reader you me "
        "bhai bhaiya didi yaar aunty uncle beta".split()
    ),
    EntityType.ORG: frozenset(
        "bank company office team support vendor department management organisation "
        "organization firm business shop store".split()
    ),
}


def _is_role_word(entity_type: str, span: str) -> bool:
    return span.casefold().rstrip(".") in _ROLE_WORDS.get(entity_type, frozenset())


_JOINABLE_GAP = re.compile(r"[\s,\-–]*")


def _join(text, spans, join_types):
    """Merge neighbouring same-type spans of the given types across separator-only gaps."""
    out: list[list] = []
    for (entity_type, start, end), score in spans:
        prev = out[-1] if out else None
        if (
            prev is not None
            and entity_type in join_types
            and prev[0] == entity_type
            and prev[2] <= start
            and _JOINABLE_GAP.fullmatch(text, prev[2], start)
        ):
            prev[2] = max(prev[2], end)
            prev[3] = min(prev[3], score)
        else:
            out.append([entity_type, start, end, score])
    return [tuple(x) for x in out]


def _strip(text: str, start: int, end: int) -> tuple[int, int]:
    """Trim surrounding whitespace and trailing sentence punctuation from a span."""
    while start < end and text[start].isspace():
        start += 1
    while end > start and (text[end - 1].isspace() or text[end - 1] in ",;:!?"):
        end -= 1
    return start, end


_TITLE_BEFORE = re.compile(
    r"(?:(?:shri|sri|shrimati|smt|kumari|kum|mr|mrs|ms|mx|dr|prof|adv|er)\.?\s+"
    r"|(?:श्री|श्रीमती|सुश्री|कुमारी|डॉ\.?)\s+)+",
    re.IGNORECASE,
)
_TITLE_AFTER = re.compile(r"(?:[\s\-]+(?:ji|jee|sahab|saheb|sahib|जी|साहब))+$", re.IGNORECASE)


def _trim_titles(text: str, start: int, end: int) -> tuple[int, int]:
    """Drop honorifics before and "-ji"-style suffixes after a name; empty if nothing is left."""
    m = _TITLE_BEFORE.match(text, start, end)
    if m:
        start = m.end()
    m = _TITLE_AFTER.search(text, start, end)
    if m and m.start() > start:
        end = m.start()
    elif m:
        return start, start
    return start, end


def ml_registry(
    model_id: str = DEFAULT_MODEL, thresholds: Mapping[str, float] | None = None
) -> Registry:
    """The built-in rule recognizers plus a GLiNER ``NerRecognizer``.

    ``thresholds`` overrides ``DEFAULT_THRESHOLDS`` per type. The model loads on first use;
    call ``warm_up()`` on the backend to load it now.
    """
    from shoji.detect.recognizers import builtin_recognizers

    merged = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    ner = NerRecognizer(GlinerBackend(model_id), thresholds=merged)
    return Registry([*builtin_recognizers(), ner])


class GlinerBackend:
    """A GLiNER checkpoint from the Hugging Face hub, run on CPU, loaded on first use.

    Calls are serialised with a lock: the proxy runs detection in worker threads, and one
    inference at a time keeps memory flat on a small machine (torch already uses every core
    for a single call).
    """

    def __init__(self, model_id: str = DEFAULT_MODEL) -> None:
        self.model_id = model_id
        self._model: Any = None
        self._lock = threading.Lock()

    def warm_up(self) -> None:
        """Load (and, the first time, download) the model now instead of on first use."""
        with self._lock:
            self._load()

    def _load(self) -> None:
        if self._model is not None:
            return
        try:
            from gliner import GLiNER
        except ImportError as exc:
            raise RuntimeError(
                "SHOJI_ML is on but GLiNER is not installed; install the ML extra: "
                'pip install -e ".[ml]"'
            ) from exc
        self._model = GLiNER.from_pretrained(self.model_id, map_location="cpu")
        self._model.eval()

    def predict(self, text: str, labels: Sequence[str], threshold: float) -> list[RawSpan]:
        with self._lock:
            self._load()
            found = self._model.predict_entities(text, list(labels), threshold=threshold)
        return [RawSpan(p["start"], p["end"], p["label"], float(p["score"])) for p in found]
