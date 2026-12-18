"""Merging rule and model detections: the overlap policy, case by case."""

import pytest

from shoji.config import Settings
from shoji.detect import Entity, EntityType, Recognizer, Registry, default_registry, resolve
from shoji.detect.ml import (
    DEFAULT_MODEL,
    DEFAULT_THRESHOLDS,
    NerRecognizer,
    RawSpan,
    ml_registry,
)
from shoji.detect.recognizers import builtin_recognizers
from shoji.redact import redact_messages


class FakeModel(Recognizer):
    """A model-like recognizer that returns fixed phrases as the given type."""

    learned = True

    def __init__(self, phrases, score=0.9, name="fake-ner"):
        self.phrases = phrases  # {phrase: type}
        self.score = score
        self.name = name
        self.entity_types = frozenset(phrases.values())

    def analyze(self, text):
        for phrase, entity_type in self.phrases.items():
            start = text.find(phrase)
            if start != -1:
                yield Entity(entity_type, start, start + len(phrase), phrase, self.score, self.name)


def found(phrases, text, min_score=0.0, score=0.9):
    registry = Registry([*builtin_recognizers(), FakeModel(phrases, score)])
    return [(e.type, e.text) for e in registry.detect(text, min_score=min_score)]


# --- Rules win -----------------------------------------------------------------------------------


def test_rule_wins_on_the_same_span():
    text = "Call 98765 43210 now"
    assert found({"98765 43210": EntityType.PERSON}, text) == [(EntityType.PHONE, "98765 43210")]


def test_rule_wins_over_a_longer_model_span_and_the_rest_is_kept():
    text = "From Rahul rahul.s@example.com today"
    assert found({"Rahul rahul.s@example.com": EntityType.PERSON}, text) == [
        (EntityType.PERSON, "Rahul"),
        (EntityType.EMAIL, "rahul.s@example.com"),
    ]


def test_model_span_inside_a_rule_span_is_dropped():
    text = "Mail neha.sen@example.com"
    assert found({"neha": EntityType.PERSON}, text) == [(EntityType.EMAIL, "neha.sen@example.com")]


def test_leftover_pieces_without_letters_or_digits_are_dropped():
    text = "ID: ABCPD1234F, ok"
    assert found({"ABCPD1234F, ": EntityType.ORG}, text) == [(EntityType.PAN, "ABCPD1234F")]


def test_model_span_cut_on_both_sides_of_a_rule_span():
    text = "Neha 98765 43210 Sen"
    assert found({"Neha 98765 43210 Sen": EntityType.PERSON}, text) == [
        (EntityType.PERSON, "Neha"),
        (EntityType.PHONE, "98765 43210"),
        (EntityType.PERSON, "Sen"),
    ]


# --- Addresses swallow what they contain ---------------------------------------------------------


def test_address_containing_a_phone_is_kept_whole():
    address = "Flat 12, MG Road, Pune 411038, ph 98765 43210"
    text = f"Deliver to {address}."
    assert found({address: EntityType.ADDRESS}, text) == [(EntityType.ADDRESS, address)]


def test_address_restores_everything_inside_it():
    address = "Flat 12, MG Road, Pune 411038, ph 98765 43210"
    registry = Registry([*builtin_recognizers(), FakeModel({address: EntityType.ADDRESS})])
    messages = [{"role": "user", "content": f"Deliver to {address}."}]
    result = redact_messages(messages, detector=registry.detect)
    assert result.messages[0]["content"] == "Deliver to <ADDRESS_1>."
    assert result.mapping.original("<ADDRESS_1>") == address


def test_address_only_partly_overlapping_a_rule_span_is_cut():
    text = "MG Road, Pune 98765 43210 x"
    assert found({"MG Road, Pune 98765": EntityType.ADDRESS}, text) == [
        (EntityType.ADDRESS, "MG Road, Pune"),
        (EntityType.PHONE, "98765 43210"),
    ]


def test_address_that_is_only_a_rule_span_loses():
    # Seen with the real model: a bare phone number labelled ADDRESS.
    text = "A. Grewal, 094561 71201, Pune 98765 43210."
    phrases = {"094561 71201": EntityType.ADDRESS}
    assert found(phrases, text) == [
        (EntityType.PHONE, "094561 71201"),
        (EntityType.PHONE, "98765 43210"),
    ]
    assert found({", 094561 71201,": EntityType.ADDRESS}, text)[0] == (
        EntityType.PHONE,
        "094561 71201",
    )


def test_address_never_swallows_an_id():
    # Seen in the Stage 6 evaluation: the model labelled "Aadhaar <number>" an ADDRESS.
    text = "PAN aur Aadhaar 2345 6789 0124 dono chahiye"
    assert found({"Aadhaar 2345 6789 0124": EntityType.ADDRESS}, text) == [
        (EntityType.AADHAAR, "2345 6789 0124"),
    ]
    text = "Flat 2, MG Road, Pune, mail a.b@example.com"
    assert found({text: EntityType.ADDRESS}, text) == [
        (EntityType.ADDRESS, "Flat 2, MG Road, Pune, mail"),
        (EntityType.EMAIL, "a.b@example.com"),
    ]


def test_only_addresses_swallow_rule_spans():
    text = "Neha Sen 98765 43210"
    assert found({text: EntityType.ORG}, text) == [
        (EntityType.ORG, "Neha Sen"),
        (EntityType.PHONE, "98765 43210"),
    ]


# --- Scores and the rest --------------------------------------------------------------------------


def test_min_score_applies_to_rules_only():
    from shoji.detect import PatternRecognizer

    weak = PatternRecognizer("weak", EntityType.CARD_NUMBER, r"Neha Sen \d+", score=0.3)
    model = FakeModel({"Neha": EntityType.PERSON}, score=0.25)
    registry = Registry([weak, model])
    text = "Neha Sen 42"
    # The weak rule span would beat the model if it counted; min_score drops it, and the
    # model's own threshold (applied inside it) decides for the model span.
    assert [(e.type, e.text) for e in registry.detect(text, min_score=0.5)] == [
        (EntityType.PERSON, "Neha")
    ]
    assert [(e.type, e.text) for e in registry.detect(text, min_score=0.2)] == [
        (EntityType.CARD_NUMBER, "Neha Sen 42")
    ]


def test_model_spans_are_resolved_among_themselves():
    text = "Sharma Traders Pvt Ltd"
    phrases = {"Sharma": EntityType.PERSON, "Sharma Traders Pvt Ltd": EntityType.ORG}
    assert found(phrases, text) == [(EntityType.ORG, text)]


def test_rules_only_registry_is_unchanged():
    text = "PAN ABCPD1234F, phone 98765 43210, mail a.b@example.com"
    registry = default_registry()
    assert registry.detect(text) == resolve(registry.analyze(text))


def test_result_does_not_depend_on_recognizer_order():
    text = "From Rahul rahul.s@example.com, Flat 2, MG Road, Pune 98765 43210"
    model = FakeModel(
        {
            "Rahul rahul.s@example.com": EntityType.PERSON,
            "Flat 2, MG Road, Pune 98765 43210": EntityType.ADDRESS,
        }  # fmt: skip
    )
    a = Registry([*builtin_recognizers(), model]).detect(text)
    b = Registry([model, *reversed(builtin_recognizers())]).detect(text)
    assert a == b


# --- Names: honorifics and -ji -------------------------------------------------------------------


class Backend:
    def __init__(self, spans):
        self.spans = spans  # [(phrase, label)]

    def predict(self, text, labels, threshold):
        out = []
        for phrase, label in self.spans:
            start = text.find(phrase)
            out.append(RawSpan(start, start + len(phrase), label, 0.9))
        return out


@pytest.mark.parametrize(
    ("span", "name"),
    [
        ("Shri Deepa Shaikh", "Deepa Shaikh"),
        ("Dr. Mehta", "Mehta"),
        ("Smt. Rekha Nair", "Rekha Nair"),
        ("Mrs Kaur", "Kaur"),
        ("Sandeep-ji", "Sandeep"),
        ("Sandeep ji", "Sandeep"),
        ("Verma sahab", "Verma"),
        ("Dr. Mehta ji", "Mehta"),
        ("श्री अमित वर्मा जी", "अमित वर्मा"),
        ("Erin Das", "Erin Das"),  # "Er" without a dot or space is a name, not a title
        ("Shrimati", "Shrimati"),  # a lone title is left alone
    ],
)
def test_person_titles_are_trimmed(span, name):
    text = f"Hello {span}, welcome."
    (e,) = NerRecognizer(Backend([(span, "person")])).analyze(text)
    assert e.text == name and text[e.start : e.end] == name


def test_titles_are_not_trimmed_from_other_types():
    text = "Visit Dr. Batra's Clinic"
    (e,) = NerRecognizer(Backend([("Dr. Batra's Clinic", "organization")])).analyze(text)
    assert e.text == "Dr. Batra's Clinic"


def test_name_forms_share_or_split_placeholders():
    # Same name in other casing = same placeholder; a first name alone is its own value.
    # Linking "Rahul" to "Rahul Sharma" is a known limit.
    text = "Rahul Sharma called. rahul sharma again. Then Rahul."
    model = FakeModel({})
    model.analyze = lambda t: [
        Entity(EntityType.PERSON, s, s + len(p), p, 0.9, "fake-ner")
        for p, s in (("Rahul Sharma", 0), ("rahul sharma", 21), ("Rahul", 46))
    ]
    registry = Registry([*builtin_recognizers(), model])
    result = redact_messages([{"role": "user", "content": text}], detector=registry.detect)
    assert result.messages[0]["content"] == (
        "<PERSON_1> called. <PERSON_1> again. Then <PERSON_2>."
    )


# --- Settings ------------------------------------------------------------------------------------


def test_ml_settings_defaults(monkeypatch):
    for var in ("SHOJI_ML", "SHOJI_ML_MODEL", "SHOJI_ML_THRESHOLDS"):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert (s.shoji_ml, s.shoji_ml_model, s.shoji_ml_thresholds) == (False, DEFAULT_MODEL, {})


def test_ml_settings_from_env(monkeypatch):
    monkeypatch.setenv("SHOJI_ML", "true")
    monkeypatch.setenv("SHOJI_ML_MODEL", "urchade/gliner_small-v2.1")
    monkeypatch.setenv("SHOJI_ML_THRESHOLDS", '{"PERSON": 0.4}')
    s = Settings(_env_file=None)
    assert s.shoji_ml and s.shoji_ml_thresholds == {"PERSON": 0.4}


def test_build_registry_off_has_no_model():
    from shoji.app import build_registry

    registry = build_registry(Settings(_env_file=None, shoji_ml=False))
    assert not any(r.learned for r in registry.recognizers)


def test_build_registry_on_adds_the_model_without_loading_it():
    from shoji.app import build_registry

    s = Settings(_env_file=None, shoji_ml=True, shoji_ml_thresholds={"PERSON": 0.4})
    (ner,) = [r for r in build_registry(s).recognizers if r.learned]
    assert ner.backend.model_id == DEFAULT_MODEL
    assert ner.backend._model is None
    assert ner.thresholds == {**DEFAULT_THRESHOLDS, EntityType.PERSON: 0.4}


def test_ml_registry_keeps_every_rule():
    names = {r.name for r in ml_registry().recognizers}
    assert {r.name for r in builtin_recognizers()} < names
