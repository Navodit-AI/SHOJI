"""Latency the proxy adds, measured against a local mock upstream.

    python eval/build_testset.py      # once
    python eval/latency.py            # rules only, plus rules + ML if the [ml] extra is there
    python eval/latency.py --n 100 --no-ml

Writes results/latency.json and results/latency.md. Nothing leaves the machine.

A mock OpenAI-compatible upstream (in this process, on localhost) answers instantly by
echoing the last user message, so a redacted prompt comes back full of placeholders and the
proxy has to restore them: the measured overhead includes detection, redaction and restore.
Streamed replies arrive in 16-character chunks, so placeholders get split across chunks.

Each prompt (the held-out split of the test set, fake values only) is sent once per setup,
non-streaming and streaming, one request at a time:

- ``direct``: client to the mock, no proxy. The baseline.
- ``proxy, pass-through``: SHOJI with ``SHOJI_REDACT=false``. The cost of the hop itself.
- ``proxy, rules``: SHOJI as shipped.
- ``proxy, rules + ML``: SHOJI with ``SHOJI_ML=true``.

Reported: p50 and p95 of end-to-end time (non-streaming), time to first token (streaming),
and SHOJI's own ``redaction_ms`` from its request records. Overhead = a setup's p50 minus
the direct p50. A real provider takes hundreds of milliseconds or more, which these numbers
leave out on purpose.
"""

import argparse
import asyncio
import json
import statistics
import sys
import threading
import time
from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_testset import load  # noqa: E402

from shoji.app import create_app  # noqa: E402
from shoji.capture import Capture  # noqa: E402
from shoji.config import Settings  # noqa: E402

RESULTS = Path(__file__).resolve().parent.parent / "results"
MOCK_PORT = 8791
CHUNK = 16


def mock_upstream() -> FastAPI:
    app = FastAPI()

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        body = await request.json()
        text = body["messages"][-1]["content"]
        base = {"id": "mock", "object": "chat.completion", "created": 0, "model": body["model"]}
        if not body.get("stream"):
            return {
                **base,
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": text},
                    }
                ],  # fmt: skip
            }

        async def events():
            for i in range(0, len(text), CHUNK):
                delta = {"index": 0, "delta": {"content": text[i : i + CHUNK]}}
                chunk = {**base, "object": "chat.completion.chunk", "choices": [delta]}
                yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
                await asyncio.sleep(0)
            yield "data: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    return app


class Server:
    """uvicorn in a thread; stopped with should_exit (see CLAUDE.md, local dev notes)."""

    def __init__(self, app, port: int):
        self.server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        while not self.server.started:
            time.sleep(0.05)
        return self

    def __exit__(self, *exc):
        self.server.should_exit = True
        self.thread.join()


def measure(url: str, prompts: list[str]) -> dict:
    total, ttft = [], []
    with httpx.Client(timeout=60) as client:
        for p in prompts[:5]:  # warm-up
            client.post(url, json={"model": "m", "messages": [{"role": "user", "content": p}]})
        for p in prompts:
            body = {"model": "m", "messages": [{"role": "user", "content": p}]}
            t = time.perf_counter()
            resp = client.post(url, json=body)
            resp.raise_for_status()
            total.append((time.perf_counter() - t) * 1000)
            if resp.json()["choices"][0]["message"]["content"] != p:
                raise AssertionError("reply was not restored to the original prompt")
            t = time.perf_counter()
            first = None
            with client.stream("POST", url, json={**body, "stream": True}) as stream:
                for line in stream.iter_lines():
                    if first is None and '"content"' in line:
                        first = (time.perf_counter() - t) * 1000
            ttft.append(first)
    return {"total_ms": stats(total), "ttft_ms": stats(ttft)}


def stats(values: list[float]) -> dict:
    values = sorted(values)
    return {
        "p50": round(statistics.median(values), 2),
        "p95": round(values[int(0.95 * (len(values) - 1))], 2),
        "mean": round(statistics.fmean(values), 2),
    }


def run_proxy(port: int, prompts: list[str], **settings) -> dict:
    records = []
    s = Settings(
        _env_file=None,
        shoji_base_url=f"http://127.0.0.1:{MOCK_PORT}/v1",
        groq_api_key="mock",
        **settings,
    )
    with Server(create_app(s, Capture([records.append])), port):
        result = measure(f"http://127.0.0.1:{port}/v1/chat/completions", prompts)
    redaction = [r.redaction_ms for r in records if r.redaction_ms is not None]
    result["redaction_ms"] = stats(redaction) if redaction else None
    return result


def markdown(report: dict) -> str:
    setups = report["setups"]
    direct = setups["direct"]
    lines = [
        "# Latency added by the proxy",
        "",
        f"Written by `python eval/latency.py` on {report['generated']}: {report['prompts']}",
        "held-out prompts, each sent once non-streaming and once streaming, one at a time,",
        "to a mock upstream on localhost that answers instantly. Milliseconds.",
        "",
        "| setup | p50 | p95 | overhead p50 | first token p50 | first token p95 |"
        " SHOJI redaction p50 | p95 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, r in setups.items():
        over = r["total_ms"]["p50"] - direct["total_ms"]["p50"]
        red = r.get("redaction_ms") or {}
        lines.append(
            f"| {name} | {r['total_ms']['p50']:.1f} | {r['total_ms']['p95']:.1f} | "
            f"{'-' if name == 'direct' else f'+{over:.1f}'} | {r['ttft_ms']['p50']:.1f} | "
            f"{r['ttft_ms']['p95']:.1f} | {red.get('p50', '-')} | {red.get('p95', '-')} |"
        )
    lines += [
        "",
        "Overhead = the setup's p50 minus the direct p50. The mock echoes the prompt, so",
        "every placeholder the proxy issues comes back and is restored; streamed replies",
        f"arrive in {CHUNK}-character chunks. `SHOJI redaction` is detection plus redaction of",
        "the request, from SHOJI's own request records. A real provider adds its own time",
        "(often 300 ms or more) on top, which these numbers leave out.",
        "",
        f"Machine: {report['machine']}.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--n", type=int, default=300, help="prompts (held-out split)")
    parser.add_argument("--no-ml", action="store_true", help="skip the rules + ML setup")
    args = parser.parse_args()
    prompts = [r["text"] for r in load() if r["split"] == "heldout"][: args.n]
    setups = {}
    with Server(mock_upstream(), MOCK_PORT):
        print("direct ...", flush=True)
        setups["direct"] = measure(f"http://127.0.0.1:{MOCK_PORT}/v1/chat/completions", prompts)
        print("proxy, pass-through ...", flush=True)
        setups["proxy, pass-through"] = run_proxy(8792, prompts, shoji_redact=False)
        print("proxy, rules ...", flush=True)
        setups["proxy, rules"] = run_proxy(8793, prompts)
        if not args.no_ml and find_spec("gliner"):
            print("proxy, rules + ML ...", flush=True)
            setups["proxy, rules + ML"] = run_proxy(8794, prompts, shoji_ml=True)
    import platform

    report = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "prompts": len(prompts),
        "machine": f"{platform.machine()} {platform.system()}, Python {platform.python_version()}",
        "setups": setups,
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "latency.json").write_text(json.dumps(report, indent=2) + "\n")
    (RESULTS / "latency.md").write_text(markdown(report))
    print((RESULTS / "latency.md").read_text())


if __name__ == "__main__":
    main()
