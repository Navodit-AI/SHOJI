"""The Stage 6 evaluation scripts: test-set building and scoring. No models, no network."""

import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

import answer_quality  # noqa: E402
import build_testset  # noqa: E402
import compare_presidio  # noqa: E402
import latency  # noqa: E402

from shoji.app import create_app  # noqa: E402
from shoji.config import Settings  # noqa: E402


def test_testset_is_reproducible_and_spans_are_exact(tmp_path):
    rows = build_testset.build(80)
    assert [s.text for _, s in rows] == [s.text for _, s in build_testset.build(80)]
    assert {sp for sp, _ in rows} == {"dev", "heldout", "handwritten", "blind"}
    for _, s in rows:
        for g in (*s.spans, *s.decoys):
            assert s.text[g.start : g.end] == g.text
    path = tmp_path / "t.jsonl"
    build_testset.write(rows, path)
    loaded = build_testset.load(path)
    assert loaded[0]["split"] == "dev" and loaded[0]["text"] == rows[0][1].text


def test_heldout_templates_are_new():
    dev_ids = {t.id for t in build_testset.TEMPLATES}
    dev_texts = {t.text for t in build_testset.TEMPLATES}
    for t in build_testset.HELDOUT:
        assert t.id not in dev_ids and t.text not in dev_texts


def _row(text, spans, decoys=(), lang="en", split="heldout"):
    def span(t, a, b):
        return {"type": t, "start": a, "end": b, "text": text[a:b]}

    return {"split": split, "text": text, "lang": lang, "template_id": "x",
            "spans": [span(*s) for s in spans], "decoys": [span(*d) for d in decoys]}  # fmt: skip


def test_score_typed_and_type_blind():
    rows = [
        _row(
            "Call Asha on 9876543210 re order 123456",
            [("PERSON", 5, 9), ("PHONE", 13, 23)],
            decoys=[("ORDER_ID", 33, 39)],
        ),  # fmt: skip
    ]
    predictions = [[
        ("PERSON", 5, 9, 0.9),        # exact hit
        ("OTHER:US_BANK", 13, 23, 0.6),  # hides the phone, but under no SHOJI type
        ("PHONE", 33, 39, 0.3),       # flags the decoy, below a 0.5 threshold
    ]]  # fmt: skip
    r = compare_presidio.score(rows, predictions, threshold=0.5)
    typed = r["typed"]["exact"]["all"]
    assert typed["PERSON"]["f1"] == 1.0
    assert typed["PHONE"]["fn"] == 1 and typed["ALL"]["tp"] == 1
    assert r["hidden"] == {"PERSON": 1.0, "PHONE": 1.0, "ALL": 1.0}
    assert r["decoys_flagged"]["ALL"] == 0.0
    assert compare_presidio.score(rows, predictions, 0.0)["decoys_flagged"]["ORDER_ID"] == 1.0


def test_presidio_threshold_is_picked_on_dev_only():
    rows = [_row("Asha here", [("PERSON", 0, 4)], split="dev"),
            _row("Ravi here", [("PERSON", 0, 4)], split="heldout")]  # fmt: skip
    run = {"predictions": [[("PERSON", 0, 4, 0.75)], [("PERSON", 0, 4, 0.35)]],
           "load_s": 0, "ms_median": 0, "ms_p95": 0, "peak_rss_mb": 0}  # fmt: skip
    out = compare_presidio.evaluate("presidio_default", run, rows)
    assert out["threshold"] == 0.0  # every threshold up to 0.7 ties on dev; the first wins
    assert out["splits"]["heldout"]["typed"]["exact"]["all"]["ALL"]["f1"] == 1.0
    shoji = compare_presidio.evaluate("shoji_rules", run, rows)
    assert shoji["threshold"] == 0.0 and shoji["dev_f1_by_threshold"] is None


def test_answer_quality_scoring():
    assert answer_quality.facts_kept("Hi Asha, call 98765 43210", ["Asha", "98765 43210"]) == 1
    assert answer_quality.facts_kept("Hi Asha", ["Asha", "98765 43210"]) == 0.5
    assert answer_quality.judge_score('{"score": 4}') == 4
    assert answer_quality.judge_score("I'd say 5.") == 5
    assert answer_quality.judge_score("no idea") is None
    assert answer_quality.PLACEHOLDER.search("Dear <PERSON_1>,")


def test_answer_quality_tasks_carry_their_facts(monkeypatch):
    rows = [r for _, r in build_testset.build(60)]
    monkeypatch.setattr(answer_quality, "load", lambda: [
        {"split": sp, **s.to_dict()} for sp, s in build_testset.build(60)])  # fmt: skip
    tasks = answer_quality.tasks(6)
    assert len(tasks) == 6 and {t["kind"] for t in tasks} == {"rewrite", "summary"}
    texts = {r.text for r in rows}
    for t in tasks:
        message = t["prompt"].split("Message: ", 1)[1]
        assert message in texts and all(f in message for f in t["facts"])


def test_mock_upstream_echo_round_trips_through_the_proxy(monkeypatch):
    """The latency setup: what the proxy sends is redacted, and the echo comes back restored."""
    from starlette.testclient import TestClient

    mock = TestClient(latency.mock_upstream())
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["messages"][-1]["content"])
        r = mock.post("/v1/chat/completions", content=request.content)
        return httpx.Response(r.status_code, headers=r.headers, content=r.content)

    settings = Settings(_env_file=None, shoji_base_url="http://mock/v1", groq_api_key="k")
    app = create_app(settings)
    prompt = "PAN ABCPD1234F, call +91 98765 43210"
    with TestClient(app) as client:
        app.state.upstream._transport = httpx.MockTransport(handler)
        body = {"model": "m", "messages": [{"role": "user", "content": prompt}]}
        reply = client.post("/v1/chat/completions", json=body).json()
        streamed = client.post("/v1/chat/completions", json={**body, "stream": True}).text
    assert "ABCPD1234F" not in sent[0] and "<PAN_1>" in sent[0]
    assert reply["choices"][0]["message"]["content"] == prompt
    chunks = [json.loads(line[6:]) for line in streamed.splitlines() if line.startswith("data: {")]
    assert "".join(c["choices"][0]["delta"].get("content", "") for c in chunks) == prompt


@pytest.mark.parametrize("values", [[1.0, 2.0, 3.0, 4.0]])
def test_latency_stats(values):
    s = latency.stats(values)
    assert s["p50"] == 2.5 and s["p95"] == 3.0 and s["mean"] == 2.5
