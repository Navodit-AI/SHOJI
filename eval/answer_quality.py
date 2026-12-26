"""Does redaction hurt the LLM's answers? The same tasks with and without SHOJI.

    python eval/build_testset.py          # once
    python eval/answer_quality.py         # uses cached replies where it has them
    python eval/answer_quality.py --n 20 --model openai/gpt-oss-20b

Needs GROQ_API_KEY in .env for any reply not yet cached. Not run in CI. Synthetic data
only: every prompt is built from the fake test set. Writes results/answer_quality.json and
results/answer_quality.md; every provider reply is cached under results/cache/, so a rerun
with the same settings makes no API calls and gives the same numbers.

Tasks come from held-out test-set samples that contain personal data, two kinds:

- ``rewrite``: turn the message into a short reply that keeps every name, number, ID and
  address exactly as written.
- ``summary``: summarise the message in one sentence, keeping the same details.

Each task is answered twice by the same model at temperature 0:

- ``plain``: sent straight to the provider.
- ``shoji``: sent through the proxy (in this process, rules + ML when the ``[ml]`` extra is
  installed), so the provider only sees placeholders and the reply is restored.

Scores:

- ``facts kept``: the share of the sample's gold values that appear verbatim in the
  answer. For ``shoji`` this needs the model to keep the placeholders intact and SHOJI to
  restore them.
- ``placeholders leaked``: answers with an unrestored ``<TYPE_N>`` left in them.
- ``judge agreement``: a second model rates, from 1 to 5, whether the two answers give the
  same information. Reported as the mean and the share rated 4 or 5.
"""

import argparse
import hashlib
import json
import os
import re
import statistics
import sys
import time
from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_testset import load  # noqa: E402
from latency import Server  # noqa: E402

from shoji.app import create_app  # noqa: E402
from shoji.config import PROVIDER_BASE_URLS, Settings  # noqa: E402

RESULTS = Path(__file__).resolve().parent.parent / "results"
CACHE = RESULTS / "cache" / "answer_quality"
PROXY_PORT = 8795
PLACEHOLDER = re.compile(r"<[A-Z_]+_\d+>")
TASKS = {
    "rewrite": "Rewrite the message below as a short, polite reply to its sender. Keep every "
    "name, number, ID, email and address exactly as written.\n\nMessage: {text}",
    "summary": "Summarise the message below in one sentence. Keep every name, number, ID, email "
    "and address exactly as written.\n\nMessage: {text}",
}
JUDGE = (
    "Two assistants answered the same request. Rate from 1 to 5 how closely answer B gives the "
    "same information as answer A (names, numbers, IDs, addresses and the point of the "
    "message). 5 = same information, 1 = different or missing information. Wording does not "
    'matter. Reply with JSON only: {{"score": <1-5>}}.\n\nRequest: {prompt}\n\n'
    "Answer A: {a}\n\nAnswer B: {b}"
)


def tasks(n: int) -> list[dict]:
    """``n`` tasks, alternating kinds, from held-out samples with at least one gold span."""
    rows = [r for r in load() if r["split"] == "heldout" and r["spans"]]
    # One sample per template first, then the rest in order, so tasks spread over templates.
    seen: set[str] = set()
    first = [r for r in rows if not (r["template_id"] in seen or seen.add(r["template_id"]))]
    rest = [r for r in rows if not any(r is f for f in first)]
    out = []
    for r in first + rest:
        kind = ("rewrite", "summary")[len(out) % 2]
        out.append({
            "id": len(out), "kind": kind, "template_id": r["template_id"], "lang": r["lang"],
            "prompt": TASKS[kind].format(text=r["text"]),
            "facts": sorted({g["text"] for g in r["spans"]}),
        })  # fmt: skip
        if len(out) == n:
            break
    return out


class Cached:
    """POSTs chat completions, caching each reply on disk by (url kind, request body)."""

    def __init__(self, client: httpx.Client, offline: bool):
        self.client, self.offline, self.calls = client, offline, 0
        CACHE.mkdir(parents=True, exist_ok=True)

    def chat(self, arm: str, url: str, body: dict, headers: dict, key_extra: str = "") -> str:
        """``key_extra`` joins the cache key: for SHOJI, the redacted text the provider gets,
        so a change in detection means a new call, not a stale reply."""
        parts = [arm, body] + ([key_extra] if key_extra else [])
        key = hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:24]
        path = CACHE / f"{key}.json"
        if path.exists():
            return json.loads(path.read_text())["content"]
        if self.offline:
            raise SystemExit(f"no cached reply for {arm}; run without --offline")
        for attempt in range(6):
            resp = self.client.post(url, json=body, headers=headers)
            if resp.status_code != 429 and resp.status_code < 500:
                break
            time.sleep(float(resp.headers.get("retry-after", 2 ** (attempt + 1))))
        resp.raise_for_status()
        self.calls += 1
        content = resp.json()["choices"][0]["message"]["content"] or ""
        path.write_text(json.dumps({"arm": arm, "content": content}, ensure_ascii=False))
        time.sleep(2.5)  # stay under the free tier's requests per minute
        return content


def facts_kept(answer: str, facts: list[str]) -> float:
    return sum(f in answer for f in facts) / len(facts)


def judge_score(text: str) -> int | None:
    m = re.search(r'"score"\s*:\s*([1-5])', text) or re.search(r"\b([1-5])\b", text)
    return int(m.group(1)) if m else None


def summarise(results: list[dict]) -> dict:
    out = {}
    for kind in ("all", *TASKS):
        rs = [r for r in results if kind in ("all", r["kind"])]
        scores = [r["judge"] for r in rs if r["judge"] is not None]
        out[kind] = {
            "tasks": len(rs),
            "facts_kept": {
                arm: round(statistics.fmean(r["facts"][arm] for r in rs), 3)
                for arm in ("plain", "shoji")
            },  # fmt: skip
            "empty_replies": {
                arm: sum(not r["answer"][arm].strip() for r in rs) for arm in ("plain", "shoji")
            },
            "placeholders_leaked": sum(
                bool(PLACEHOLDER.search(r["answer"]["shoji"])) for r in rs
            ),  # fmt: skip
            "judge_mean": round(statistics.fmean(scores), 2) if scores else None,
            "judge_4_or_5": round(sum(s >= 4 for s in scores) / len(scores), 3) if scores else None,
        }
    return out


def markdown(report: dict) -> str:
    s = report["summary"]
    lines = [
        "# Answer quality with and without redaction",
        "",
        f"Written by `python eval/answer_quality.py` on {report['generated']}. Model "
        f"`{report['model']}`, judge `{report['judge_model']}`, temperature 0, "
        f"{s['all']['tasks']} tasks from the held-out test split (fake data only). SHOJI "
        f"detector: {report['detector']}.",
        "",
        "| tasks | n | facts kept, plain | facts kept, via SHOJI | empty replies (plain / SHOJI) |"
        " placeholders left | judge agreement (mean of 5) | judge 4 or 5 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for kind, r in s.items():
        lines.append(
            f"| {kind} | {r['tasks']} | {r['facts_kept']['plain']:.2f} | "
            f"{r['facts_kept']['shoji']:.2f} | "
            f"{r['empty_replies']['plain']} / {r['empty_replies']['shoji']} | "
            f"{r['placeholders_leaked']} | "
            f"{r['judge_mean']} | {r['judge_4_or_5']:.2f} |"
        )
    lines += [
        "",
        "`facts kept` is the share of each sample's personal-data values that appear verbatim",
        "in the answer. `placeholders left` counts answers where a `<TYPE_N>` code came back",
        "unrestored (the model changed it). `empty replies` are answers with no text (the model",
        "spent its token budget on reasoning); they score 0 facts. Replies are cached in",
        "`results/cache/`, so a rerun makes no API calls.",
    ]
    worst = sorted(report["results"], key=lambda r: r["facts"]["shoji"] - r["facts"]["plain"])
    misses = [r for r in worst if r["facts"]["shoji"] < r["facts"]["plain"]][:5]
    if misses:
        lines += ["", "## Where SHOJI lost facts", "", "| task | template | plain | SHOJI |",
                  "| --- | --- | ---: | ---: |"]  # fmt: skip
        for r in misses:
            lines.append(f"| {r['id']} {r['kind']} | {r['template_id']} | "
                         f"{r['facts']['plain']:.2f} | {r['facts']['shoji']:.2f} |")  # fmt: skip
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--n", type=int, default=40, help="number of tasks")
    parser.add_argument("--model", default="openai/gpt-oss-20b")
    parser.add_argument("--judge-model", default="openai/gpt-oss-120b")
    parser.add_argument("--no-ml", action="store_true", help="SHOJI with rules only")
    parser.add_argument("--ml-model", help="GLiNER model for SHOJI (default: the shipped one)")
    parser.add_argument("--offline", action="store_true", help="fail instead of calling the API")
    args = parser.parse_args()

    ml = not args.no_ml and find_spec("gliner") is not None
    settings = Settings(shoji_ml=ml, **({"shoji_ml_model": args.ml_model} if args.ml_model else {}))
    key = settings.groq_api_key or os.environ.get("GROQ_API_KEY", "")
    if not key and not args.offline:
        raise SystemExit("GROQ_API_KEY is not set (see .env.example)")
    groq = PROVIDER_BASE_URLS["groq"] + "/chat/completions"
    proxy = f"http://127.0.0.1:{PROXY_PORT}/v1/chat/completions"
    auth = {"Authorization": f"Bearer {key}"}
    detector = f"rules + ML ({settings.shoji_ml_model})" if settings.shoji_ml else "rules only"
    playground = f"http://127.0.0.1:{PROXY_PORT}/api/playground"

    def body(model, prompt):
        return {"model": model, "temperature": 0, "max_tokens": 600,
                "messages": [{"role": "user", "content": prompt}]}  # fmt: skip

    results = []
    with httpx.Client(timeout=120) as client, Server(create_app(settings), PROXY_PORT):
        api = Cached(client, args.offline)
        for t in tasks(args.n):
            req = body(args.model, t["prompt"])
            plain = api.chat("plain", groq, req, auth)
            redacted = client.post(playground, json={"text": t["prompt"]}).json()["redacted"]
            via = api.chat("shoji", proxy, req, {}, key_extra=redacted)
            verdict = api.chat(
                "judge",
                groq,
                body(args.judge_model, JUDGE.format(prompt=t["prompt"], a=plain, b=via)),
                auth,
            )
            results.append({
                **{k: t[k] for k in ("id", "kind", "template_id", "lang")},
                "facts": {"plain": facts_kept(plain, t["facts"]),
                          "shoji": facts_kept(via, t["facts"])},
                "answer": {"plain": plain, "shoji": via},
                "judge": judge_score(verdict),
            })  # fmt: skip
            print(f"task {t['id']:>2} {t['kind']:<8} plain {results[-1]['facts']['plain']:.2f} "
                  f"shoji {results[-1]['facts']['shoji']:.2f} judge {results[-1]['judge']}",
                  flush=True)  # fmt: skip
    report = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "model": args.model,
        "judge_model": args.judge_model,
        "detector": detector,
        "api_calls_this_run": api.calls,
        "summary": summarise(results),
        "results": results,
    }
    (RESULTS / "answer_quality.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    )
    (RESULTS / "answer_quality.md").write_text(markdown(report))
    print((RESULTS / "answer_quality.md").read_text())


if __name__ == "__main__":
    main()
