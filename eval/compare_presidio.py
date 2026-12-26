"""Detection quality: SHOJI (rules only, rules + ML) against Microsoft Presidio.

    python eval/build_testset.py            # once, writes results/testset.jsonl
    python eval/compare_presidio.py         # all systems
    python eval/compare_presidio.py --systems shoji_rules presidio_default
    python eval/compare_presidio.py --ft-model <user>/shoji-gliner-pii-in   # adds shoji_ml_ft

Needs the ``[eval]`` extra (Presidio + the spaCy model) and, for ``shoji_ml``, the ``[ml]``
extra. Writes results/detection.json and results/detection.md. Synthetic data only; nothing
leaves the machine except one-time model downloads.

Systems:

- ``shoji_rules``: SHOJI as shipped with ``SHOJI_ML=false`` (min score 0.5).
- ``shoji_ml``: SHOJI as shipped with ``SHOJI_ML=true`` (rules + the default GLiNER model).
- ``presidio_default``: Presidio's ``AnalyzerEngine()`` out of the box (spaCy
  ``en_core_web_lg``). Its India recognizers ship disabled and it ignores organisations.
- ``presidio_india``: Presidio given every advantage it offers for this data: the PAN,
  Aadhaar and GSTIN recognizers switched on, Indian phone numbers, organisations kept.

SHOJI runs with its shipped defaults. Each Presidio system gets the score threshold that
gives it the best overall F1 on the ``dev`` split, picked from a sweep, and is then scored
with that threshold on ``heldout``. Every system runs in its own subprocess so peak memory
is measured alone.

Scoring, per split and per type: precision, recall and F1, ``exact`` (type and both offsets
match) and ``overlap`` (same type, at least one shared character, one-to-one). Presidio's
labels are mapped to SHOJI's (``LOCATION`` to ``ADDRESS``, ``PHONE_NUMBER`` to ``PHONE``,
...); a Presidio label with no SHOJI counterpart is left out of the typed scores. Because a
firewall only has to hide data, not name it, there is also a type-blind view: the share of
gold spans that any detection overlaps (``hidden``) and the share of look-alike decoys that
any detection overlaps (``decoys flagged``, lower is better).
"""

import argparse
import json
import os
import resource
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_testset import load  # noqa: E402

from shoji.detect.entity import EntityType  # noqa: E402
from shoji.detect.metrics import TypeScore, score_spans  # noqa: E402

RESULTS = Path(__file__).resolve().parent.parent / "results"
SYSTEMS = ("shoji_rules", "shoji_ml", "shoji_ml_no_pin", "presidio_default", "presidio_india")
FT_SYSTEM = "shoji_ml_ft"  # only with --ft-model
FT_ENV = "SHOJI_EVAL_FT_MODEL"
LABELS = {
    "shoji_rules": "SHOJI rules",
    "shoji_ml": "SHOJI rules + ML",
    "shoji_ml_no_pin": "SHOJI rules + ML, no PIN address rule",
    FT_SYSTEM: "SHOJI rules + fine-tuned ML",
    "presidio_default": "Presidio (default)",
    "presidio_india": "Presidio (India recognizers on)",
}
TYPES = tuple(str(t) for t in EntityType)
PRESIDIO_MAP = {
    "PERSON": "PERSON",
    "PHONE_NUMBER": "PHONE",
    "EMAIL_ADDRESS": "EMAIL",
    "CREDIT_CARD": "CARD_NUMBER",
    "IP_ADDRESS": "IP_ADDRESS",
    "LOCATION": "ADDRESS",
    "ORGANIZATION": "ORG",
    "IN_PAN": "PAN",
    "IN_AADHAAR": "AADHAAR",
    "IN_GSTIN": "GSTIN",
}
THRESHOLDS = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
MATCHES = ("exact", "overlap")
SPLITS = ("dev", "heldout", "handwritten", "blind")
SELECT_BY = "overlap"  # match kind used to pick a Presidio threshold on dev


# --- workers (each runs in its own process) ---------------------------------------------


def _shoji(ml: bool, pin_rule: bool = True, model: str | None = None):
    from shoji.app import build_registry
    from shoji.config import Settings
    from shoji.detect import Registry

    settings = Settings(_env_file=None, shoji_ml=ml)
    if model:
        settings = Settings(_env_file=None, shoji_ml=ml, shoji_ml_model=model)
    registry = build_registry(settings)
    if not pin_rule:  # ablation: what the PIN-anchored address rule adds
        registry = Registry(r for r in registry.recognizers if r.name != "address_in")
    registry.warm_up()

    def run(text):
        return [
            (str(e.type), e.start, e.end, e.score)
            for e in registry.detect(text, min_score=settings.shoji_min_score)
        ]

    return run


def _presidio(india: bool):
    from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
    from presidio_analyzer.nlp_engine import NlpEngineProvider

    if not india:
        engine = AnalyzerEngine()
    else:
        from presidio_analyzer.predefined_recognizers import (
            InAadhaarRecognizer,
            InGstinRecognizer,
            InPanRecognizer,
            PhoneRecognizer,
        )

        nlp = NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "en", "model_name": "en_core_web_lg"}],
                "ner_model_configuration": {
                    "model_to_presidio_entity_mapping": {
                        "PER": "PERSON",
                        "PERSON": "PERSON",
                        "NORP": "NRP",
                        "FAC": "LOCATION",
                        "LOC": "LOCATION",
                        "GPE": "LOCATION",
                        "LOCATION": "LOCATION",
                        "ORG": "ORGANIZATION",
                        "ORGANIZATION": "ORGANIZATION",
                        "DATE": "DATE_TIME",
                        "TIME": "DATE_TIME",
                    },  # fmt: skip
                    "low_confidence_score_multiplier": 0.4,
                    "low_score_entity_names": [],
                    "labels_to_ignore": [
                        "CARDINAL",
                        "EVENT",
                        "LANGUAGE",
                        "LAW",
                        "MONEY",
                        "ORDINAL",
                        "PERCENT",
                        "PRODUCT",
                        "QUANTITY",
                        "WORK_OF_ART",
                    ],  # fmt: skip
                },
            }
        ).create_engine()
        registry = RecognizerRegistry()
        registry.load_predefined_recognizers(nlp_engine=nlp)
        registry.remove_recognizer("PhoneRecognizer")
        for r in (
            PhoneRecognizer(supported_regions=("IN", "US", "UK")),
            InPanRecognizer(),
            InAadhaarRecognizer(),
            InGstinRecognizer(),
        ):
            registry.add_recognizer(r)
        engine = AnalyzerEngine(registry=registry, nlp_engine=nlp)

    def run(text):
        return [
            (PRESIDIO_MAP.get(r.entity_type, "OTHER:" + r.entity_type), r.start, r.end, r.score)
            for r in engine.analyze(text, language="en")
        ]

    return run


def worker(system: str, out: Path) -> None:
    rows = load()
    t0 = time.perf_counter()
    run = {
        "shoji_rules": lambda: _shoji(False),
        "shoji_ml": lambda: _shoji(True),
        "shoji_ml_no_pin": lambda: _shoji(True, pin_rule=False),
        FT_SYSTEM: lambda: _shoji(True, model=os.environ[FT_ENV]),
        "presidio_default": lambda: _presidio(False),
        "presidio_india": lambda: _presidio(True),
    }[system]()
    for r in rows[:3]:  # first calls are slower
        run(r["text"])
    load_s = time.perf_counter() - t0
    predictions, times = [], []
    for r in rows:
        t = time.perf_counter()
        predictions.append(run(r["text"]))
        times.append((time.perf_counter() - t) * 1000)
    times.sort()
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    out.write_text(
        json.dumps(
            {
                "predictions": predictions,
                "load_s": round(load_s, 1),
                "ms_median": round(times[len(times) // 2], 2),
                "ms_p95": round(times[int(0.95 * (len(times) - 1))], 2),
                "peak_rss_mb": round(rss / 2**20 if sys.platform == "darwin" else rss / 2**10),
            }
        )
    )


def run_system(system: str, ft_model: str | None = None) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.json"
        env = {**os.environ, **({FT_ENV: ft_model} if ft_model else {})}
        subprocess.run(
            [sys.executable, __file__, "--worker", system, "--out", str(out)], check=True, env=env
        )
        return json.loads(out.read_text())


# --- scoring ----------------------------------------------------------------------------


def _summary(scores: dict[str, TypeScore]) -> dict:
    out = {
        t: {
            "tp": s.tp,
            "fp": s.fp,
            "fn": s.fn,
            "precision": round(s.precision, 3),
            "recall": round(s.recall, 3),
            "f1": round(s.f1, 3),
        }  # fmt: skip
        for t, s in scores.items()
        if t in TYPES
    }
    total = TypeScore(*(sum(getattr(s, k) for t, s in scores.items() if t in TYPES)
                        for k in ("tp", "fp", "fn")))  # fmt: skip
    out["ALL"] = {"tp": total.tp, "fp": total.fp, "fn": total.fn,
                  "precision": round(total.precision, 3), "recall": round(total.recall, 3),
                  "f1": round(total.f1, 3)}  # fmt: skip
    return out


def _overlaps(a, b) -> bool:
    return a[1] < b[2] and b[1] < a[2]


def score(rows: list[dict], predictions: list, threshold: float) -> dict:
    """Typed scores (exact, overlap; overall and per language) and the type-blind view."""
    pairs = defaultdict(list)
    hidden = defaultdict(lambda: [0, 0])  # type -> [overlapped, total]
    decoys = defaultdict(lambda: [0, 0])
    for r, pred in zip(rows, predictions, strict=True):
        kept = [p for p in pred if p[3] >= threshold]
        typed = {(t, a, b) for t, a, b, _ in kept if t in TYPES}
        gold = {(g["type"], g["start"], g["end"]) for g in r["spans"]}
        pairs["all"].append((gold, typed))
        pairs[r["lang"]].append((gold, typed))
        for g in gold:
            hidden[g[0]][1] += 1
            hidden[g[0]][0] += any(_overlaps(g, p) for p in kept)
        for d in r["decoys"]:
            span = (d["type"], d["start"], d["end"])
            decoys[d["type"]][1] += 1
            decoys[d["type"]][0] += any(_overlaps(span, p) for p in kept)

    def rate(counts):
        out = {t: round(h / n, 3) for t, (h, n) in sorted(counts.items())}
        h, n = (sum(c[i] for c in counts.values()) for i in (0, 1))
        out["ALL"] = round(h / n, 3) if n else 0.0
        return out

    return {
        "typed": {
            m: {k: _summary(score_spans(v, match=m)) for k, v in pairs.items()} for m in MATCHES
        },
        "hidden": rate(hidden),
        "decoys_flagged": rate(decoys),
    }


def evaluate(system: str, run: dict, rows: list[dict]) -> dict:
    preds = run["predictions"]
    by_split = {sp: [i for i, r in enumerate(rows) if r["split"] == sp] for sp in SPLITS}

    def split_score(sp, th):
        idx = by_split[sp]
        return score([rows[i] for i in idx], [preds[i] for i in idx], th)

    if system.startswith("presidio"):
        sweep = {th: split_score("dev", th)["typed"][SELECT_BY]["all"]["ALL"]["f1"]
                 for th in THRESHOLDS}  # fmt: skip
        threshold = max(sweep, key=sweep.get)
        sweep = {str(k): v for k, v in sweep.items()}
    else:
        threshold, sweep = 0.0, None  # SHOJI's own min score is already applied
    return {
        "system": LABELS[system],
        "threshold": threshold,
        "dev_f1_by_threshold": sweep,
        "load_s": run["load_s"],
        "ms_per_text": {"median": run["ms_median"], "p95": run["ms_p95"]},
        "peak_rss_mb": run["peak_rss_mb"],
        "splits": {sp: split_score(sp, threshold) for sp in SPLITS},
    }


# --- report -----------------------------------------------------------------------------


def _f(x: float) -> str:
    return f"{x:.2f}"


def markdown(report: dict) -> str:
    systems = report["systems"]
    names = list(systems)
    head = "| | " + " | ".join(systems[s]["system"] for s in names) + " |"
    rule = "| --- |" + " ---: |" * len(names)
    lines = [
        "# Detection: SHOJI vs Presidio",
        "",
        f"Written by `python eval/compare_presidio.py` on {report['generated']}. Synthetic test",
        f"set from `eval/build_testset.py` ({report['testset']['samples']} samples). The",
        "`heldout` split uses sentence templates written only for evaluation, so it is the",
        "number to quote; `handwritten` (36 hand-written sentences, address styles the",
        "generator lacks) is the clean check for addresses; `blind` (30 hand-written sentences",
        "of names, organisations and role-word traps, written before fine-tuning) is the clean",
        "check for names and organisations; `dev` is the split SHOJI was developed against.",
        "",
    ]
    for sp in ("heldout", "handwritten", "blind", "dev"):
        lines += [f"## {sp}: F1 per type (overlap match)", "", head, rule]
        for t in (*TYPES, "ALL"):
            cells = []
            for s in names:
                r = systems[s]["splits"][sp]["typed"]["overlap"]["all"].get(t)
                cells.append(_f(r["f1"]) if r else "-")
            label = f"**{t}**" if t == "ALL" else t
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        for m in MATCHES:
            for k in ("precision", "recall", "f1"):
                cells = [_f(systems[s]["splits"][sp]["typed"][m]["all"]["ALL"][k]) for s in names]
                lines.append(f"| all, {m} {k} | " + " | ".join(cells) + " |")
        lines += ["", f"### {sp}: overall F1 by language (overlap)", "", head, rule]
        for lang in ("en", "hinglish", "hi"):
            cells = [_f(systems[s]["splits"][sp]["typed"]["overlap"][lang]["ALL"]["f1"])
                     for s in names]  # fmt: skip
            lines.append(f"| {lang} | " + " | ".join(cells) + " |")
        lines += ["", f"### {sp}: type-blind (would it be hidden at all?)", "", head, rule]
        for t in (*TYPES, "ALL"):
            if t not in systems[names[0]]["splits"][sp]["hidden"]:
                continue
            cells = [_f(systems[s]["splits"][sp]["hidden"][t]) for s in names]
            label = f"**hidden, {t}**" if t == "ALL" else f"hidden, {t}"
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        for t in systems[names[0]]["splits"][sp]["decoys_flagged"]:
            cells = [_f(systems[s]["splits"][sp]["decoys_flagged"][t]) for s in names]
            label = f"**decoys flagged, {t}**" if t == "ALL" else f"decoys flagged, {t}"
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        lines.append("")
    lines += ["## Cost", "", head, rule]
    lines.append("| score threshold | " + " | ".join(
        "shipped" if not s.startswith("presidio") else str(systems[s]["threshold"])
        for s in names) + " |")  # fmt: skip
    lines.append("| ms per text, median | " + " | ".join(
        str(systems[s]["ms_per_text"]["median"]) for s in names) + " |")  # fmt: skip
    lines.append("| ms per text, p95 | " + " | ".join(
        str(systems[s]["ms_per_text"]["p95"]) for s in names) + " |")  # fmt: skip
    lines.append("| peak memory, MB | " + " | ".join(
        str(systems[s]["peak_rss_mb"]) for s in names) + " |")  # fmt: skip
    lines.append("| load time, s | " + " | ".join(
        str(systems[s]["load_s"]) for s in names) + " |")  # fmt: skip
    lines += [
        "",
        "## Notes",
        "",
        "- Presidio labels are mapped to SHOJI's; Presidio has no IFSC or UPI recognizer, so",
        "  those rows are SHOJI-only. `LOCATION` is scored as `ADDRESS`: Presidio tags places,",
        "  not whole postal addresses, which is why the overlap match is the headline.",
        "- Presidio thresholds were picked on `dev` from "
        + ", ".join(str(t) for t in THRESHOLDS)
        + "; SHOJI keeps its shipped defaults.",
        "- The test set is generated by this repo, so it is cleaner and narrower than real",
        "  text. It measures the formats and contexts listed in `results/testset.md`, nothing",
        "  more.",
        f"- Machine: {report['machine']}.",
    ]
    return "\n".join(lines) + "\n"


def _version(pkg: str) -> str:
    try:
        return version(pkg)
    except PackageNotFoundError:
        return "not installed"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--systems", nargs="+", choices=SYSTEMS, default=list(SYSTEMS))
    parser.add_argument("--ft-model", help="a fine-tuned GLiNER (Hub id or path) to add")
    parser.add_argument("--worker", choices=(*SYSTEMS, FT_SYSTEM), help=argparse.SUPPRESS)
    parser.add_argument("--out", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.out)
        return
    rows = load()
    systems = {}
    names = list(args.systems)
    if args.ft_model:
        names.insert(names.index("shoji_ml") + 1 if "shoji_ml" in names else 0, FT_SYSTEM)
    for s in names:
        print(f"running {LABELS[s]} ...", flush=True)
        systems[s] = evaluate(s, run_system(s, args.ft_model), rows)
        if s == FT_SYSTEM:
            systems[s]["model"] = args.ft_model
    cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"],
                         capture_output=True, text=True).stdout.strip()  # fmt: skip
    report = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "testset": {
            "samples": len(rows),
            "splits": {sp: sum(r["split"] == sp for r in rows) for sp in SPLITS},
        },  # fmt: skip
        "machine": f"{cpu or sys.platform}, Python {sys.version.split()[0]}, presidio-analyzer "
        f"{_version('presidio-analyzer')}, spaCy {_version('spacy')}, gliner {_version('gliner')}",
        "systems": systems,
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "detection.json").write_text(json.dumps(report, indent=2) + "\n")
    (RESULTS / "detection.md").write_text(markdown(report))
    print((RESULTS / "detection.md").read_text())


if __name__ == "__main__":
    main()
