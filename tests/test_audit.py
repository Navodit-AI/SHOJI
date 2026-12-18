"""The audit log, the dashboard API and the playground. Upstream mocked; synthetic data only."""

import json
import sqlite3
from datetime import UTC, datetime

import httpx
import pytest
import respx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from shoji.app import CONVERSATION_HEADER, create_app
from shoji.audit import AuditLog, percentile
from shoji.capture import RequestRecord
from shoji.config import PROVIDER_BASE_URLS, Settings

URL = f"{PROVIDER_BASE_URLS['groq']}/chat/completions"
PAN, PHONE, AADHAAR, UPI = "ABCPD1234F", "+91 98765 43210", "2345 6789 0124", "priya@okaxis"
PROMPT = f"PAN {PAN}, Aadhaar {AADHAAR}. Pay {UPI} or call {PHONE}."
VALUES = [PAN, PHONE, AADHAAR, UPI]


def settings(tmp_path=None, **overrides):
    values = {"groq_api_key": "k", "shoji_retry_backoff": 0, **overrides}
    if tmp_path is not None:
        values.setdefault("shoji_audit_db", str(tmp_path / "audit.db"))
    return Settings(_env_file=None, **values)


def completion(content):
    message = {"role": "assistant", "content": content}
    return {"id": "c", "object": "chat.completion", "choices": [{"index": 0, "message": message}]}


def record(started_at, counts=None, status=200, **kw):
    r = RequestRecord(request_id="r", provider="groq", started_at=started_at, **kw)
    r.status, r.entity_counts = status, counts or {}
    return r


# --- AuditLog ----------------------------------------------------------------------------------


def test_percentile():
    assert percentile([], 50) is None
    assert percentile([5.0], 95) == 5.0
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile(list(range(1, 101)), 95) == 95.05


def test_stats_and_history():
    log = AuditLog(":memory:")
    log(record("2026-12-10T10:00:00+00:00", {"PAN": 1, "PHONE": 2}, upstream_latency_ms=100))
    log(record("2026-12-11T09:00:00+00:00", {"PAN": 1}, upstream_latency_ms=300))
    log(record("2026-12-11T10:00:00+00:00", status=502, error_type="upstream_unavailable"))

    s = log.stats()
    assert (s["requests"], s["errors"], s["entities"], s["requests_with_entities"]) == (3, 1, 4, 2)
    assert s["by_type"] == {"PAN": 2, "PHONE": 2}
    assert s["by_day"] == [
        {"day": "2026-12-10", "requests": 1, "errors": 0, "entities": 3,
         "by_type": {"PAN": 1, "PHONE": 2}},
        {"day": "2026-12-11", "requests": 2, "errors": 1, "entities": 1, "by_type": {"PAN": 1}},
    ]  # fmt: skip
    assert s["latency_ms"]["upstream"] == {"p50": 200.0, "p95": 290.0}
    assert s["latency_ms"]["redaction"] == {"p50": None, "p95": None}

    later = log.stats(since=datetime(2026, 12, 11, tzinfo=UTC))
    assert later["requests"] == 2 and later["by_type"] == {"PAN": 1}

    page = log.requests(limit=2)
    assert page["total"] == 3 and len(page["items"]) == 2
    assert page["items"][0]["error_type"] == "upstream_unavailable"
    assert page["items"][1]["entity_counts"] == {"PAN": 1}
    assert log.requests(limit=2, offset=2)["items"][0]["entity_counts"] == {"PAN": 1, "PHONE": 2}


def test_naive_since_is_utc():
    log = AuditLog(":memory:")
    log(record("2026-12-11T09:00:00+00:00"))
    assert log.stats(since=datetime(2026, 12, 11, 8))["requests"] == 1
    assert log.stats(since=datetime(2026, 12, 11, 10))["requests"] == 0


def test_file_is_owner_only(tmp_path):
    path = tmp_path / "a.db"
    AuditLog(path).close()
    assert path.stat().st_mode & 0o777 == 0o600


# --- Wired into the proxy ----------------------------------------------------------------------


@respx.mock
def test_no_value_or_placeholder_reaches_the_database(tmp_path):
    reply = "Noted <PAN_1> and <PHONE_1>."
    respx.post(URL).mock(return_value=httpx.Response(200, json=completion(reply)))
    s = settings(
        tmp_path,
        shoji_vault_key=Fernet.generate_key().decode(),
        shoji_vault_path=str(tmp_path / "vault.db"),
    )
    with TestClient(create_app(s)) as c:
        body = {"model": "m", "messages": [{"role": "user", "content": PROMPT}]}
        c.post("/v1/chat/completions", json=body, headers={CONVERSATION_HEADER: "conv-9"})
        c.post("/v1/chat/completions", json={**body, "stream": True})
        c.post("/api/playground", json={"text": PROMPT})

    raw = (tmp_path / "audit.db").read_bytes()
    dump = "\n".join(sqlite3.connect(tmp_path / "audit.db").iterdump())
    for secret in [*VALUES, "<PAN_1>", "<PHONE_1>", "conv-9", "Noted"]:
        assert secret not in dump and secret.encode() not in raw


@respx.mock
def test_api_reports_proxied_requests(tmp_path):
    respx.post(URL).mock(return_value=httpx.Response(200, json=completion("ok")))
    with TestClient(create_app(settings(tmp_path))) as c:
        body = {"model": "m", "messages": [{"role": "user", "content": PROMPT}]}
        c.post("/v1/chat/completions", json=body)
        c.post("/v1/chat/completions", json={"model": "m", "messages": []})
        stats = c.get("/api/stats").json()
        history = c.get("/api/requests", params={"limit": 1}).json()
        future = c.get("/api/stats", params={"since": "2999-01-01T00:00:00Z"}).json()

    assert stats["enabled"] and stats["requests"] == 2 and stats["entities"] == 4
    assert stats["by_type"] == {"AADHAAR": 1, "PAN": 1, "PHONE": 1, "UPI_ID": 1}
    assert stats["latency_ms"]["upstream"]["p50"] is not None
    assert history["total"] == 2 and len(history["items"]) == 1
    assert history["items"][0]["route"] == "chat" and history["items"][0]["model"] == "m"
    assert future["requests"] == 0


def test_api_without_audit_log_says_so():
    with TestClient(create_app(settings())) as c:
        stats = c.get("/api/stats").json()
        history = c.get("/api/requests").json()
    assert stats["enabled"] is False and stats["requests"] == 0 and stats["by_day"] == []
    assert history == {"enabled": False, "total": 0, "limit": 50, "offset": 0, "items": []}


def test_requests_paging_is_validated():
    with TestClient(create_app(settings())) as c:
        assert c.get("/api/requests", params={"limit": 0}).status_code == 422
        assert c.get("/api/requests", params={"offset": -1}).status_code == 422


# --- Playground --------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(settings(tmp_path, shoji_default_model="m"))) as c:
        yield c


def test_playground_detects_and_redacts_without_calling_the_llm(client):
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(URL)
        resp = client.post("/api/playground", json={"text": PROMPT})
    assert not route.called
    out = resp.json()
    assert out["original"] == PROMPT
    assert out["redacted"] == "PAN <PAN_1>, Aadhaar <AADHAAR_1>. Pay <UPI_ID_1> or call <PHONE_1>."
    assert "".join(s["text"] for s in out["segments"]) == PROMPT
    found = [(s["type"], s["text"], s["placeholder"]) for s in out["segments"] if "type" in s]
    assert found == [
        ("PAN", PAN, "<PAN_1>"),
        ("AADHAAR", AADHAAR, "<AADHAAR_1>"),
        ("UPI_ID", UPI, "<UPI_ID_1>"),
        ("PHONE", PHONE, "<PHONE_1>"),
    ]
    assert out["entity_counts"] == {"AADHAAR": 1, "PAN": 1, "PHONE": 1, "UPI_ID": 1}
    assert out["llm"] is None
    item = client.get("/api/requests").json()["items"][0]
    assert item["route"] == "playground" and item["model"] is None


def test_playground_repeated_value_shares_a_placeholder(client):
    out = client.post("/api/playground", json={"text": f"{PAN} and {PAN.lower()}"}).json()
    assert out["redacted"] == "<PAN_1> and <PAN_1>"


def test_playground_segments_handle_devanagari(client):
    text = f"आधार {AADHAAR} है"
    out = client.post("/api/playground", json={"text": text}).json()
    assert [s["text"] for s in out["segments"]] == ["आधार ", AADHAAR, " है"]


@respx.mock
def test_playground_calls_llm_with_redacted_text(client):
    route = respx.post(URL).mock(
        return_value=httpx.Response(200, json=completion("Call <PHONE_1> about <PAN_1>."))
    )
    out = client.post("/api/playground", json={"text": PROMPT, "call_llm": True}).json()
    sent = json.loads(route.calls[0].request.content)
    assert sent["model"] == "m"
    assert sent["messages"] == [{"role": "user", "content": out["redacted"]}]
    assert out["llm"] == {
        "model": "m",
        "raw": "Call <PHONE_1> about <PAN_1>.",
        "restored": f"Call {PHONE} about {PAN}.",
    }


@respx.mock
def test_playground_provider_error(client):
    respx.post(URL).mock(return_value=httpx.Response(429, json={"error": {"message": "slow"}}))
    resp = client.post("/api/playground", json={"text": PROMPT, "call_llm": True})
    assert resp.status_code == 502
    assert resp.json()["llm"] == {"error": "The provider returned HTTP 429."}
    assert resp.json()["redacted"].startswith("PAN <PAN_1>")


@respx.mock
def test_playground_unreachable_provider(client):
    respx.post(URL).mock(side_effect=httpx.ConnectError("down"))
    resp = client.post("/api/playground", json={"text": PROMPT, "call_llm": True})
    assert resp.status_code == 502 and "reach" in resp.json()["llm"]["error"]


def test_playground_needs_a_model_to_call_the_llm():
    with TestClient(create_app(settings())) as c:
        resp = c.post("/api/playground", json={"text": PROMPT, "call_llm": True})
    assert resp.status_code == 400 and "model" in resp.json()["llm"]["error"]


def test_playground_limits(client):
    assert client.post("/api/playground", json={"text": ""}).status_code == 422
    assert client.post("/api/playground", json={"text": "x" * 5001}).status_code == 413


def test_playground_never_touches_the_vault(tmp_path):
    vault_path = tmp_path / "vault.db"
    s = settings(
        tmp_path,
        shoji_vault_key=Fernet.generate_key().decode(),
        shoji_vault_path=str(vault_path),
    )
    with TestClient(create_app(s)) as c:
        c.post("/api/playground", json={"text": PROMPT}, headers={CONVERSATION_HEADER: "c1"})
    rows = sqlite3.connect(vault_path).execute("SELECT count(*) FROM vault_entries").fetchone()
    assert rows == (0,)


def test_empty_stats_matches_an_empty_log():
    from shoji.audit import empty_stats

    assert empty_stats() == AuditLog(":memory:").stats()


def test_total_latency_counts_only_requests_that_reached_the_provider():
    log = AuditLog(":memory:")
    log(record("2026-12-11T09:00:00+00:00", upstream_latency_ms=900, total_latency_ms=1000))
    log(record("2026-12-11T09:01:00+00:00", total_latency_ms=0.3, route="playground"))
    s = log.stats()
    assert s["latency_ms"]["total"] == {"p50": 1000.0, "p95": 1000.0}
