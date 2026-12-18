"""Build the Stage 6 synthetic test set: Indian-format personal data with gold spans.

    python eval/build_testset.py              # default size
    python eval/build_testset.py --n 300      # samples per split

Writes results/testset.jsonl (one sample per line) and results/testset.md (counts).

Two splits, both seeded so every run writes the same file:

- ``dev``: the templates in ``shoji.synthetic``. SHOJI's recognizers were built and tuned
  while looking at these, so scores here flatter SHOJI.
- ``heldout``: the templates below, written for this evaluation and never used to tune a
  recognizer or a threshold. They reuse the same value generators (the formats are the
  formats) but put the values in new sentences, new orders and new contexts. This is the
  split to quote.

Fake values only: every number, name and address comes from the seeded generators.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from shoji.synthetic import TEMPLATES, Sample, SyntheticCorpus, Template

RESULTS = Path(__file__).resolve().parent.parent / "results"
TESTSET = RESULTS / "testset.jsonl"
SEEDS = {"dev": 61, "heldout": 62}

HELDOUT: tuple[Template, ...] = (
    # English: support desks, forms, forwarded messages
    Template(
        "h_bank_change",
        "en",
        "Hi team, please change the payout account for {PERSON} to IFSC {IFSC}. "
        "Their registered mobile is {PHONE}.",
    ),
    Template("h_form", "en", "Name: {PERSON}\nPAN: {PAN}\nAadhaar: {AADHAAR}\nMobile: {PHONE}"),
    Template(
        "h_forward",
        "en",
        "Forwarding this from {PERSON} ({EMAIL}): card ending in a long number {CARD_NUMBER} "
        "was charged twice.",
    ),
    Template(
        "h_tax_query",
        "en",
        "Can you check whether GSTIN {GSTIN} matches the PAN {PAN} on our purchase invoice?",
    ),
    Template("h_upi_split", "en", "Split the dinner bill four ways; send my share to {UPI_ID}."),
    Template(
        "h_delivery",
        "en",
        "Deliver to {ADDRESS} between 6 and 8 pm. Ask for {PERSON}, or call {PHONE}.",
    ),
    Template(
        "h_hr",
        "en",
        "{PERSON} joined {ORG} last month; please verify the Aadhaar {AADHAAR} for payroll.",
    ),
    Template(
        "h_intro",
        "en",
        "Let me introduce {PERSON} from {ORG}. You can reach them at {EMAIL}.",
    ),
    Template(
        "h_log",
        "en",
        "Login attempt from {IP_ADDRESS} for user {EMAIL} was blocked at 02:13.",
    ),
    Template(
        "h_landlord",
        "en",
        "My landlord {PERSON} wants the rent agreement to list {ADDRESS} as the property.",
    ),
    Template(
        "h_two_people",
        "en",
        "{PERSON} will hand the keys to {OTHER_PERSON} on Sunday; both have the code.",
    ),
    Template(
        "h_wallet",
        "en",
        "Refund failed. Try UPI {UPI_ID} first, then the card {CARD_NUMBER} if that bounces.",
    ),
    Template(
        "h_summary",
        "en",
        "Summarise the complaint: customer {PERSON}, phone {PHONE}, says {ORG} never "
        "delivered the order.",
    ),
    # Hinglish: chat-style messages with code-switching
    Template(
        "h_hi_rent",
        "hinglish",
        "Bhaiya rent {UPI_ID} pe bhej diya hai, receipt {EMAIL} pe mail kar dena.",
    ),
    Template(
        "h_hi_kyc",
        "hinglish",
        "Bank wale bol rahe hain PAN {PAN} aur Aadhaar {AADHAAR} dono chahiye KYC ke liye.",
    ),
    Template(
        "h_hi_mom",
        "hinglish",
        "Mummy ka number {PHONE} hai, unko {ADDRESS} wale ghar ka address bhej do.",
    ),
    Template(
        "h_hi_job",
        "hinglish",
        "{PERSON} ko {ORG} se offer aaya hai, salary account ka IFSC {IFSC} hai.",
    ),
    Template(
        "h_hi_gst",
        "hinglish",
        "Is GSTIN {GSTIN} wale vendor ne invoice galat bheja, {PERSON} se baat karo.",
    ),
    Template(
        "h_hi_card",
        "hinglish",
        "Yaar {CARD_NUMBER} wala card block karwana hai, customer care {PHONE} pe call kiya.",
    ),
    Template(
        "h_hi_wifi",
        "hinglish",
        "Office ka server {IP_ADDRESS} down hai, {PERSON} ko bolo restart kare.",
    ),
    Template(
        "h_hi_shaadi",
        "hinglish",
        "Shaadi ka card {PERSON} aur {OTHER_PERSON} ke naam se chhapwana hai.",
    ),
    # Devanagari
    Template("h_dev_upi", "hi", "पैसे {UPI_ID} पर भेज दीजिए, धन्यवाद।"),
    Template("h_dev_pan", "hi", "मेरा पैन {PAN} है और आधार {AADHAAR} है।"),
    Template("h_dev_person", "hi", "{PERSON_HI} जी से {PHONE} पर बात कर लीजिए।"),
    Template("h_dev_address", "hi", "नया पता {ADDRESS_HI} है, सामान वहीं भेजना।"),
    # Personal data next to look-alikes
    Template(
        "h_order_phone",
        "en",
        "Return request for order {ORDER_ID}: pickup from {PERSON}, phone {PHONE}.",
    ),
    Template(
        "h_ref_card",
        "en",
        "Ref no. {NON_CARD} declined; the customer wants to use {CARD_NUMBER} again.",
    ),
    Template(
        "h_hi_tracking",
        "hinglish",
        "AWB {NON_MOBILE} ka status pata karo, {EMAIL} pe update bhejna.",
    ),
    Template(
        "h_city_person",
        "en",
        "{PERSON} is moving from {PLACE} next week and needs a new SIM on {PHONE}.",
    ),
    # Negatives: look-alikes only, or no personal data
    Template("h_neg_pnr", "en", "PNR {NON_MOBILE} is waitlisted; any chance it confirms?"),
    Template("h_neg_ticket", "en", "Ticket {ORDER_ID} was closed without a reply on 04/11/2026."),
    Template("h_neg_utr", "en", "UTR {NON_CARD} shows success but the merchant says unpaid."),
    Template("h_neg_city", "en", "Which is cheaper for a weekend trip from {PLACE}, train or bus?"),
    Template(
        "h_neg_words",
        "en",
        "A [[NAME_WORD:Rose]] by any other name; the [[NAME_WORD:Joy]] of reading it twice.",
    ),
    Template(
        "h_neg_hi_city",
        "hinglish",
        "{PLACE} mein aaj bahut traffic hai, [[NAME_WORD:asha]] hai jaldi khulega.",
    ),
    Template(
        "h_neg_hi_plain",
        "hinglish",
        "GST return kab tak file karna hota hai? Late fee kitni lagti hai?",
    ),
    Template("h_neg_plain", "en", "How long does a PAN card reprint usually take to arrive?"),
)


def build(n: int) -> list[tuple[str, Sample]]:
    """``n`` samples per split, dev first. Same ``n``, same file."""
    out = []
    for split, templates in (("dev", TEMPLATES), ("heldout", HELDOUT)):
        out += [(split, s) for s in SyntheticCorpus(SEEDS[split], templates).samples(n)]
    return out


def write(rows: list[tuple[str, Sample]], path: Path = TESTSET) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for split, s in rows:
            f.write(json.dumps({"split": split, **s.to_dict()}, ensure_ascii=False) + "\n")


def load(path: Path = TESTSET) -> list[dict]:
    """The test set as written: dicts with split, text, spans, decoys, lang, template_id."""
    if not path.exists():
        raise SystemExit(f"{path} not found; run python eval/build_testset.py first")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def markdown(rows: list[tuple[str, Sample]]) -> str:
    splits = ("dev", "heldout")
    gold = {sp: Counter(g.type for s_, s in rows if s_ == sp for g in s.spans) for sp in splits}
    decoys = {sp: Counter(d.type for s_, s in rows if s_ == sp for d in s.decoys) for sp in splits}
    samples = {sp: Counter(s.lang for s_, s in rows if s_ == sp) for sp in splits}
    lines = [
        "# Synthetic test set",
        "",
        "Written by `python eval/build_testset.py`. Fake values only. `dev` uses the templates",
        "SHOJI was developed against; `heldout` uses templates written only for evaluation.",
        "",
        "| | dev | heldout |",
        "| --- | ---: | ---: |",
        f"| templates | {len(TEMPLATES)} | {len(HELDOUT)} |",
    ]
    for lang in ("en", "hinglish", "hi"):
        lines.append(f"| samples ({lang}) | {samples['dev'][lang]} | {samples['heldout'][lang]} |")
    lines += ["", "| gold type | dev | heldout |", "| --- | ---: | ---: |"]
    for t in sorted(set(gold["dev"]) | set(gold["heldout"])):
        lines.append(f"| {t} | {gold['dev'][t]} | {gold['heldout'][t]} |")
    lines += ["", "| decoy (must not be reported) | dev | heldout |", "| --- | ---: | ---: |"]
    for t in sorted(set(decoys["dev"]) | set(decoys["heldout"])):
        lines.append(f"| {t} | {decoys['dev'][t]} | {decoys['heldout'][t]} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--n", type=int, default=600, help="samples per split")
    args = parser.parse_args()
    rows = build(args.n)
    write(rows)
    (RESULTS / "testset.md").write_text(markdown(rows), encoding="utf-8")
    print(f"wrote {len(rows)} samples to {TESTSET}")


if __name__ == "__main__":
    main()
