"""Training data for fine-tuning GLiNER on Indian names, addresses and organisations.

    python eval/finetune/make_data.py                  # writes eval/finetune/data/*.jsonl
    python eval/finetune/make_data.py --train 6000 --val 600

Run by the Kaggle notebook next to this file (``finetune_gliner.ipynb``). Fake data only,
from ``shoji.synthetic``.

What the model sees:

- Samples from the ``dev`` templates in ``shoji.synthetic`` and from ``TRAIN_TEMPLATES``
  below, with seeds the evaluation never uses. The ``heldout``, ``handwritten`` and
  ``blind`` evaluation sentences (``eval/build_testset.py``) are never used for training.
- Only the three model types are labelled (person, address, organization). Structured
  values (phones, PANs, ...) are left unlabelled: the rules handle them, and they teach
  the model that an ID is not a name.
- Look-alikes are unlabelled on purpose: a city on its own, a word that is also a name
  ("asha" as hope), and ``TRAIN_TEMPLATES`` full of role words, kinship terms and
  institutions ("customer", "Mummy", "the bank", "Office") that the base model tags as
  people or companies. The Stage 6 error analysis on ``heldout`` showed these mistakes, so
  after fine-tuning the ``heldout`` PERSON and ORG scores are optimistic; the ``blind``
  split, written after these templates, is the clean check.

Format (GLiNER's): one JSON object per line, ``{"tokenized_text": [...], "ner": [[first
token, last token, label], ...], "ner_labels": [the three labels]}``, tokens split the way
GLiNER splits them at inference.
"""

import argparse
import json
import re
from pathlib import Path

from shoji.synthetic import TEMPLATES, SyntheticCorpus, Template

OUT = Path(__file__).resolve().parent / "data"
SEEDS = {"train": 1701, "val": 1702}  # the evaluation uses 61 and 62
LABELS = {"PERSON": "person", "ADDRESS": "address", "ORG": "organization"}
_TOKEN = re.compile(r"\w+(?:[-_]\w+)*|\S")  # gliner's WhitespaceTokenSplitter

# Role words, kinship terms and institutions next to real names and organisations.
TRAIN_TEMPLATES: tuple[Template, ...] = (
    Template("t_customer", "en", "The customer {PERSON} says the refund never reached {PHONE}."),
    Template("t_client", "en", "Our client wants the invoice addressed to {ORG}, not to them."),
    Template("t_sir", "en", "Dear Sir, please find attached the documents for {PERSON}."),
    Template("t_madam", "en", "Madam, the account holder {PERSON} has asked for a new card."),
    Template("t_manager", "en", "My manager asked me to email the Office about leave."),
    Template("t_bank", "en", "The Bank called twice today; I told them to contact {PERSON}."),
    Template("t_hospital", "en", "Take him to the Hospital first, then call {OTHER_PERSON}."),
    Template("t_police", "en", "The Police Station near our office has the complaint copy."),
    Template("t_support", "en", "Support Team, my order is missing. Contact me at {EMAIL}."),
    Template("t_hr", "en", "HR Department at {ORG} still has not sent the relieving letter."),
    Template("t_landlord", "en", "The landlord wants rent by the 5th; tenant {PERSON} agreed."),
    Template("t_doctor", "en", "Doctor said rest for a week. {PERSON} will cover my shift."),
    Template("t_team", "en", "Hi Team, {PERSON} from {ORG} will join the call at 4."),
    Template("t_mummy", "hinglish", "Mummy bol rahi hai {PERSON} ko kal ghar bulao."),
    Template("t_papa", "hinglish", "Papa ka phone {PHONE} band hai, {OTHER_PERSON} se baat karo."),
    Template("t_bhaiya", "hinglish", "Bhaiya, {UPI_ID} pe paise bhej diye, check karo."),
    Template("t_didi", "hinglish", "Didi ne bola {PERSON} ka form bhar dena."),
    Template("t_uncle", "hinglish", "Uncle ji ka ghar {ADDRESS} pe hai, wahan chale jao."),
    Template("t_aunty", "hinglish", "Aunty ko bata dena ki {PERSON} aaj nahi aayega."),
    Template("t_office", "hinglish", "Office mein bol dena main late aaunga, {PERSON} ko bhi."),
    Template("t_bank_hi", "hinglish", "Bank wale bol rahe hain {ORG} ka statement chahiye."),
    Template("t_sir_hi", "hinglish", "Sir, {PERSON} ka salary slip {EMAIL} pe bhej dijiye."),
    Template("t_yaar", "hinglish", "Yaar Is baar {PLACE} chalte hain, {PERSON} bhi aayega."),
    Template("t_pe", "hinglish", "Kal Subah {ORG} pe meeting hai, Time pe aana."),
    Template("t_dev_paise", "hi", "पैसे भेज दिए हैं, {PERSON_HI} जी को बता दीजिए।"),
    Template("t_dev_mummy", "hi", "मम्मी ने कहा है कि {PERSON_HI} को फ़ोन कर लो।"),
    Template("t_dev_bank", "hi", "बैंक वालों ने {PERSON_HI} का खाता बंद कर दिया।"),
    Template("t_dev_send", "hi", "सामान {ADDRESS_HI} पर भेज देना, जल्दी।"),
    Template("t_dev_office", "hi", "दफ़्तर में बता देना कि {PERSON_HI} आज छुट्टी पर है।"),
    Template("t_city_only", "en", "Flights from {PLACE} are cheaper this month."),
    Template("t_city_person", "en", "{PERSON} grew up in {PLACE} but lives at {ADDRESS} now."),
    Template("t_org_city", "en", "{ORG} is opening a second branch in {PLACE}."),
)


def tokens(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(), m.start(), m.end()) for m in _TOKEN.finditer(text)]


def to_gliner(sample) -> dict | None:
    """The sample in GLiNER's format, or None if a gold span does not fall on token edges."""
    toks = tokens(sample.text)
    starts = {s: i for i, (_, s, _) in enumerate(toks)}
    ends = {e: i for i, (_, _, e) in enumerate(toks)}
    ner = []
    for g in sample.spans:
        if g.type not in LABELS:
            continue
        if g.start not in starts or g.end not in ends:
            return None
        ner.append([starts[g.start], ends[g.end], LABELS[g.type]])
    # Every example is scored on all three labels, as at inference, so a sentence with no
    # name still teaches "no person here".
    return {
        "tokenized_text": [t for t, _, _ in toks],
        "ner": ner,
        "ner_labels": list(LABELS.values()),
    }


def build(split: str, n: int) -> list[dict]:
    corpus = SyntheticCorpus(SEEDS[split], TEMPLATES + TRAIN_TEMPLATES)
    out = []
    for sample in corpus:
        row = to_gliner(sample)
        if row is not None:
            out.append(row)
        if len(out) == n:
            return out
    raise AssertionError("unreachable")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--train", type=int, default=6000)
    parser.add_argument("--val", type=int, default=600)
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    for split, n in (("train", args.train), ("val", args.val)):
        rows = build(split, n)
        with (OUT / f"{split}.jsonl").open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        labelled = sum(bool(r["ner"]) for r in rows)
        print(f"{split}: {len(rows)} samples, {labelled} with labels -> {OUT / split}.jsonl")


if __name__ == "__main__":
    main()
