"""Check a running public-demo deployment from the outside. Makes no LLM calls.

    python scripts/smoke_demo.py http://localhost:7860          # the Docker image
    python scripts/smoke_demo.py http://localhost:7860 --rules-only  # deploy/render image
    python scripts/smoke_demo.py https://shoji.onrender.com --rules-only   # the Render demo

Waits for the server (the ML model loads at start-up; a sleeping free host wakes up), then
checks that demo mode is on, the dashboard is built and served, the proxy endpoint is closed,
the playground redacts a built-in sample (with rules and the model, or with ``--rules-only``
rules only, the model reported off), and non-sample text is never sent to the LLM.
Exits non-zero on the first failure. Uses the synthetic samples only.
"""

import argparse
import sys
import time

import httpx

sys.path.insert(0, "src")
from shoji.demo import SAMPLES  # noqa: E402

# Values in SAMPLES[1] that must not survive redaction: two rule types, two model types.
RULE_HIDE = {"PHONE": "98765 43210", "ADDRESS": "Pune 411001"}
MODEL_HIDE = {"PERSON": "Aarav Dutta", "ORG": "Kavya Textiles"}


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f": {detail}" if detail and not ok else ""))
    if not ok:
        sys.exit(1)


def wait_ready(client: httpx.Client, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            if client.get("/health").status_code == 200:
                return
        except httpx.TransportError:
            pass
        if time.monotonic() > deadline:
            check(f"server answers /health within {timeout:.0f}s", False, "no answer")
        time.sleep(2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("base_url")
    parser.add_argument("--timeout", type=float, default=180, help="seconds to wait for start")
    parser.add_argument("--rules-only", action="store_true", help="expect the NER model off")
    args = parser.parse_args()

    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=60) as client:
        wait_ready(client, args.timeout)
        check("server is up", True)

        config = client.get("/api/config").json()
        check("demo mode is on", config.get("demo") is True, config)
        want_ml = not args.rules_only
        check(f"ML detection is {'on' if want_ml else 'off'}", config.get("ml") is want_ml, config)

        page = client.get("/dashboard/")
        check("dashboard is served", page.status_code == 200, page.status_code)
        check("dashboard is the built app", "not built" not in page.text, page.text[:200])

        proxy = client.post(
            "/v1/chat/completions",
            json={"model": "x", "messages": [{"role": "user", "content": "hi"}]},
        )
        check("proxy endpoint is closed (403)", proxy.status_code == 403, proxy.status_code)

        r = client.post("/api/playground", json={"text": SAMPLES[1]})
        check("playground answers", r.status_code == 200, r.text[:200])
        body = r.json()
        must_hide = RULE_HIDE if args.rules_only else {**RULE_HIDE, **MODEL_HIDE}
        for entity_type, value in must_hide.items():
            check(
                f"{entity_type} redacted",
                value not in body["redacted"] and entity_type in body["entity_counts"],
                body["redacted"],
            )

        r = client.post(
            "/api/playground", json={"text": "Not a sample: call Neha Sen.", "call_llm": True}
        )
        check("non-sample text is not sent to the LLM (403)", r.status_code == 403, r.text[:200])
        check("refusal says why", "samples" in (r.json().get("llm") or {}).get("error", ""))

    print("demo smoke test passed")


if __name__ == "__main__":
    main()
