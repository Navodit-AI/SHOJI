"""Public demo mode: proxy off, LLM only for samples, rate limits. Upstream mocked."""

import json
import re
from pathlib import Path

import httpx
import respx
from fastapi.testclient import TestClient

from shoji.app import create_app
from shoji.config import PROVIDER_BASE_URLS, Settings
from shoji.demo import SAMPLES, RateLimiter

URL = f"{PROVIDER_BASE_URLS['groq']}/chat/completions"
SAMPLE = SAMPLES[0]


def demo_client(**overrides) -> TestClient:
    s = Settings(
        _env_file=None,
        groq_api_key="k",
        shoji_demo=True,
        shoji_default_model="m",
        **overrides,
    )
    return TestClient(create_app(s))


def completion(content: str) -> dict:
    return {"choices": [{"index": 0, "message": {"role": "assistant", "content": content}}]}


def test_samples_match_the_dashboard():
    ts = (Path(__file__).resolve().parent.parent / "dashboard/src/samples.ts").read_text()
    texts = []
    for block in re.findall(r"text:\s*((?:\s*\"[^\"]*\"\s*\+?)+)", ts):
        texts.append("".join(re.findall(r"\"([^\"]*)\"", block)))
    assert tuple(texts) == SAMPLES


def test_config_reports_demo_mode():
    with demo_client() as c:
        assert c.get("/api/config").json() == {"demo": True, "default_model": "m", "ml": False}


@respx.mock
def test_proxy_endpoint_is_off():
    route = respx.post(URL)
    with demo_client() as c:
        resp = c.post("/v1/chat/completions", json={"model": "m", "messages": []})
    assert resp.status_code == 403
    assert resp.json()["error"]["type"] == "demo_disabled"
    assert not route.called


@respx.mock
def test_only_samples_go_to_the_llm():
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=completion("ok")))
    with demo_client() as c:
        own = c.post("/api/playground", json={"text": "Call 98765 43210", "call_llm": True})
        sample = c.post("/api/playground", json={"text": SAMPLE, "call_llm": True})
    assert own.status_code == 403
    assert own.json()["redacted"] == "Call <PHONE_1>"  # redaction still shown
    assert "samples" in own.json()["llm"]["error"]
    assert sample.status_code == 200 and sample.json()["llm"]["restored"] == "ok"
    assert route.call_count == 1
    sent = json.loads(route.calls[0].request.content)
    assert sent["model"] == "m" and sent["max_tokens"] == 400


@respx.mock
def test_other_models_are_refused():
    route = respx.post(URL)
    with demo_client() as c:
        resp = c.post("/api/playground", json={"text": SAMPLE, "call_llm": True, "model": "big"})
    assert resp.status_code == 403 and not route.called


@respx.mock
def test_llm_calls_are_rate_limited_per_ip():
    respx.post(URL).mock(return_value=httpx.Response(200, json=completion("ok")))
    body = {"text": SAMPLE, "call_llm": True}
    with demo_client(shoji_demo_llm_per_ip_per_hour=2) as c:
        a = [c.post("/api/playground", json=body, headers={"X-Forwarded-For": "1.1.1.1"})
             for _ in range(3)]  # fmt: skip
        other = c.post("/api/playground", json=body, headers={"X-Forwarded-For": "2.2.2.2"})
    assert [r.status_code for r in a] == [200, 200, 429]
    assert "limit" in a[2].json()["llm"]["error"]
    assert other.status_code == 200


def test_rate_limiter_windows():
    now = [0.0]
    limiter = RateLimiter(per_key=2, key_window=10, total=3, total_window=5, clock=lambda: now[0])
    assert limiter.allow("a") and limiter.allow("a")
    assert not limiter.allow("a")  # per-key limit
    assert limiter.allow("b")
    assert not limiter.allow("c")  # global limit
    now[0] = 6  # global window passed, per-key window not
    assert not limiter.allow("a") and limiter.allow("c")
    now[0] = 11
    assert limiter.allow("a")


def test_demo_off_keeps_everything():
    with TestClient(create_app(Settings(_env_file=None, groq_api_key="k"))) as c:
        assert c.get("/api/config").json()["demo"] is False
