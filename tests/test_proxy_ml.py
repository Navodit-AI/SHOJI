"""ML detection inside the proxy, with a fake NER backend. Upstream mocked; synthetic data only."""

import json
import threading

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from shoji.app import create_app
from shoji.capture import Capture
from shoji.config import PROVIDER_BASE_URLS, Settings
from shoji.detect import Registry
from shoji.detect.__main__ import main as detect_main
from shoji.detect.ml import GlinerBackend, NerRecognizer, RawSpan
from shoji.detect.recognizers import builtin_recognizers

URL = f"{PROVIDER_BASE_URLS['groq']}/chat/completions"
NAME, ADDRESS, PHONE = "Aarav Dutta", "Flat 12, MG Road, Pune 411001", "+91 98765 43210"
PROMPT = f"Ship to {NAME} at {ADDRESS}. Call {PHONE}."


class FakeBackend:
    """Finds fixed phrases; counts warm-ups and remembers which thread ran each call."""

    def __init__(self, phrases):
        self.phrases = phrases
        self.warmups = 0
        self.threads = []

    def warm_up(self):
        self.warmups += 1

    def predict(self, text, labels, threshold):
        self.threads.append(threading.get_ident())
        out = []
        for phrase, label in self.phrases.items():
            i = text.find(phrase)
            if i != -1:
                out.append(RawSpan(i, i + len(phrase), label, 0.95))
        return out


def fake_registry(backend):
    return Registry([*builtin_recognizers(), NerRecognizer(backend)])


def settings(**overrides):
    return Settings(_env_file=None, groq_api_key="k", shoji_retry_backoff=0, **overrides)


def completion(content):
    message = {"role": "assistant", "content": content}
    return {"id": "c", "object": "chat.completion", "choices": [{"index": 0, "message": message}]}


@pytest.fixture
def backend():
    return FakeBackend({NAME: "person", ADDRESS: "address"})


def test_model_is_warmed_up_once_at_startup(backend):
    app = create_app(settings(), registry=fake_registry(backend))
    assert backend.warmups == 0
    with TestClient(app):
        assert backend.warmups == 1
    assert backend.warmups == 1


def test_rules_only_app_does_not_warm_anything():
    registry = Registry(builtin_recognizers())
    assert not registry.learned
    with TestClient(create_app(settings(), registry=registry)) as c:
        assert c.get("/health").status_code == 200


@respx.mock
def test_names_and_addresses_are_redacted_and_restored(backend):
    reply = "Parcel for <PERSON_1> at <ADDRESS_1>; I'll call <PHONE_1>."
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=completion(reply)))
    records = []
    app = create_app(settings(), Capture([records.append]), registry=fake_registry(backend))
    with TestClient(app) as c:
        body = {"model": "m", "messages": [{"role": "user", "content": PROMPT}]}
        resp = c.post("/v1/chat/completions", json=body)

    sent = json.loads(route.calls[0].request.content)["messages"][0]["content"]
    assert sent == "Ship to <PERSON_1> at <ADDRESS_1>. Call <PHONE_1>."
    for value in (NAME, ADDRESS, PHONE):
        assert value not in sent
    assert resp.json()["choices"][0]["message"]["content"] == (
        f"Parcel for {NAME} at {ADDRESS}; I'll call {PHONE}."
    )
    (record,) = records
    assert record.entity_counts == {"ADDRESS": 1, "PERSON": 1, "PHONE": 1}
    assert record.redaction_ms is not None and record.redaction_ms >= 0


@respx.mock
def test_model_runs_off_the_event_loop_thread(backend):
    respx.post(URL).mock(return_value=httpx.Response(200, json=completion("ok")))
    app = create_app(settings(), registry=fake_registry(backend))
    loop_thread = []

    @app.get("/thread")
    async def thread():
        loop_thread.append(threading.get_ident())
        return {}

    with TestClient(app) as c:
        c.get("/thread")
        c.post(
            "/v1/chat/completions",
            json={"model": "m", "messages": [{"role": "user", "content": PROMPT}]},
        )
    assert backend.threads and loop_thread[0] not in backend.threads


def test_missing_ml_extra_fails_startup_clearly(monkeypatch):
    def no_gliner(self):
        raise RuntimeError("SHOJI_ML is on but GLiNER is not installed; install the ML extra")

    monkeypatch.setattr(GlinerBackend, "_load", no_gliner)
    app = create_app(settings(shoji_ml=True))
    with pytest.raises(RuntimeError, match="GLiNER is not installed"):
        with TestClient(app):
            pass


def test_gliner_import_error_message(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "gliner":
            raise ImportError("no gliner")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(RuntimeError, match=r'pip install -e "\.\[ml\]"'):
        GlinerBackend("any/model").warm_up()


def test_cli_ml_flag_shows_rules_and_model_together(monkeypatch, capsys, backend):
    import shoji.detect.__main__ as cli

    monkeypatch.setattr(cli, "_registry", lambda ml, model: fake_registry(backend))
    assert detect_main(["--ml", "--json", PROMPT]) == 0
    found = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(f["type"], f["recognizer"]) for f in found] == [
        ("PERSON", "ner"),
        ("ADDRESS", "address_in"),  # same span from the PIN rule and the model: the rule wins
        ("PHONE", "phone_in"),
    ]
    assert backend.warmups == 1


def test_cli_ml_without_extra_exits_with_message(monkeypatch, capsys):
    def no_gliner(self):
        raise RuntimeError("GLiNER is not installed")

    monkeypatch.setattr(GlinerBackend, "_load", no_gliner)
    assert detect_main(["--ml", "text"]) == 2
    assert "GLiNER is not installed" in capsys.readouterr().err


@respx.mock
def test_vault_works_when_detection_runs_in_a_worker_thread(backend, tmp_path):
    from cryptography.fernet import Fernet

    from shoji.app import CONVERSATION_HEADER

    route = respx.post(URL).mock(return_value=httpx.Response(200, json=completion("<PERSON_1>")))
    s = settings(
        shoji_vault_key=Fernet.generate_key().decode(), shoji_vault_path=str(tmp_path / "v.db")
    )
    headers = {CONVERSATION_HEADER: "conv-1"}
    with TestClient(create_app(s, registry=fake_registry(backend))) as c:
        first = {"model": "m", "messages": [{"role": "user", "content": PROMPT}]}
        c.post("/v1/chat/completions", json=first, headers=headers)
        # A later turn that drops the history still restores the name from the vault.
        later = {"model": "m", "messages": [{"role": "user", "content": "Thanks!"}]}
        resp = c.post("/v1/chat/completions", json=later, headers=headers)
    assert len(route.calls) == 2
    assert resp.json()["choices"][0]["message"]["content"] == NAME
