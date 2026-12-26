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

- ``handwritten``: 36 sentences written by hand in Stage 7, before the address rule was run
  on them, in address styles the generator never produces (C/o, Near, Opp., Sector, Ward,
  village and district, landmarks; a third with no PIN code). The address rule was designed
  after looking at ``heldout`` misses, so for addresses this split is the clean check.

Fake values only: every number, name and address comes from the seeded generators or, in
``handwritten``, is made up (real city names, invented houses and people).
"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from shoji.synthetic import TEMPLATES, GoldSpan, Sample, SyntheticCorpus, Template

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


# {{TYPE:text}} marks a gold span. Every personal value in a sentence is marked.
HANDWRITTEN: tuple[tuple[str, str], ...] = (
    (
        "en",
        "Courier for {{PERSON:Meena Iyer}}, {{ADDRESS:C/o R. Iyer, 14 Temple Street, Mylapore, Chennai 600004}}.",
    ),
    (
        "en",
        "Send the cheque to {{ADDRESS:Near Hanuman Mandir, Ward No. 9, Sitapur, Uttar Pradesh 261001}}.",
    ),
    (
        "en",
        "Our new office is at {{ADDRESS:3rd Floor, Prestige Plaza, Opp. City Mall, Sector 18, Noida 201301}}.",
    ),
    (
        "en",
        "{{PERSON:Harish Negi}}, {{ADDRESS:Village Kandara, PO Rudraprayag, Dist. Rudraprayag, Uttarakhand 246171}}",
    ),
    (
        "en",
        "Pickup from {{ADDRESS:Shop No. 7, Ganesh Market, Station Road, Nashik 422001}} at noon.",
    ),
    (
        "en",
        "Bill to: {{ORG:Kavya Exports Pvt Ltd}}, {{ADDRESS:Unit 204, Atlantis Business Park, Andheri East, Mumbai 400069}}.",
    ),
    (
        "en",
        "Tenant {{PERSON:Rohit Saxena}} lives at {{ADDRESS:Tower B, Flat 1102, Sunshine Heights, Gurugram 122018}}.",
    ),
    ("en", "Return address: {{ADDRESS:Behind Govt. Hospital, Civil Lines, Jhansi 284001}}"),
    (
        "en",
        "Hand it over at {{ADDRESS:Door No. 4-56/2, Gandhi Nagar, Vijayawada, Andhra Pradesh 520003}}.",
    ),
    (
        "en",
        "My grandmother still lives in {{ADDRESS:H.No. 221, Gali No. 3, Krishna Colony, Ambala Cantt 133001}}.",
    ),
    (
        "en",
        "Deliver to {{ADDRESS:Plot No. 88, Phase II, Industrial Area, Mohali 160055}}; call {{PHONE:98140 22567}}.",
    ),
    ("en", "The form lists {{ADDRESS:45/2 MG Road, Camp, Pune 411001}} as the permanent address."),
    ("en", "Ship the samples to {{ADDRESS:Room 12, Hostel 4, IIT Campus, Powai, Mumbai 400076}}."),
    (
        "en",
        "{{ADDRESS:Ground Floor, 17 Lake View Road, Kalighat, Kolkata 700026}} is where {{PERSON:Debashis Roy}} runs his clinic.",
    ),
    (
        "en",
        "Write to {{PERSON:Fatima Ansari}} at {{ADDRESS:Flat 3B, Noor Manzil, Mohammed Ali Road, Mumbai 400003}}.",
    ),
    ("en", "Send the parcel to {{ADDRESS:Opp. Bus Stand, Main Bazaar, Kullu}} before Friday."),
    ("en", "She moved to {{ADDRESS:Lane 5, Koregaon Park, Pune}} last month."),
    ("en", "{{PERSON:Arjun Menon}} stays near {{ADDRESS:Kaloor Stadium, Kochi}} with his parents."),
    ("en", "Meet me at {{ADDRESS:12th Cross, Indiranagar 2nd Stage, Bengaluru}} around 7."),
    ("en", "The lease is for {{ADDRESS:Bungalow 6, Defence Colony, New Delhi}}."),
    ("en", "Our warehouse is in {{ADDRESS:Survey No. 112, Chakan MIDC, Pune district}}."),
    (
        "hinglish",
        "Bhai {{ADDRESS:Flat 9, Shanti Kunj, Ashok Vihar, Delhi 110052}} pe courier bhej dena.",
    ),
    (
        "hinglish",
        "Mera naya ghar {{ADDRESS:Gali No. 4, Laxmi Nagar, Delhi 110092}} mein hai, {{PERSON:Sonu}} ko bata dena.",
    ),
    (
        "hinglish",
        "{{PERSON:Pooja}} ka address {{ADDRESS:B-204, Green Valley Apartments, Wakad, Pune 411057}} hai.",
    ),
    (
        "hinglish",
        "Shaadi ka card {{ADDRESS:Near Ram Mandir, Purani Basti, Raipur}} wale ghar pe bhejna.",
    ),
    ("hinglish", "Tiffin {{ADDRESS:Hostel C, Room 214, Manipal}} pe chahiye roz."),
    (
        "hinglish",
        "Papa ka office {{ADDRESS:2nd Floor, Laxmi Complex, Ring Road, Surat 395002}} mein shift ho gaya.",
    ),
    (
        "hinglish",
        "Maal {{ADDRESS:Godown 3, Transport Nagar, Indore}} pe utarna, {{PERSON:Raju}} wahan milega.",
    ),
    ("hi", "पार्सल {{ADDRESS:फ्लैट 12, गंगा अपार्टमेंट, लाजपत नगर, दिल्ली 110024}} पर भेज दीजिए।"),
    ("hi", "{{PERSON:सुनीता देवी}}, {{ADDRESS:ग्राम रामपुर, पोस्ट बेलवा, जिला गोरखपुर 273001}}"),
    ("hi", "हमारा पता {{ADDRESS:हनुमान मंदिर के पास, सदर बाज़ार, आगरा}} है।"),
    ("hi", "चिट्ठी {{ADDRESS:मकान नं. 45, गली नं. 2, शिवाजी नगर, भोपाल}} पर भेजनी है।"),
    (
        "en",
        "Name: {{PERSON:Kiran Joshi}}\nAddress: {{ADDRESS:Qtr No. 17, Railway Colony, Bhusawal 425201}}\nPhone: {{PHONE:+91 94221 37780}}",
    ),
    (
        "en",
        "Invoice to {{ORG:Sharma Hardware}}, {{ADDRESS:Chandni Chowk, Delhi 110006}}, GST extra.",
    ),
    (
        "en",
        "Drop the keys with {{PERSON:Mr. Pillai}} at {{ADDRESS:Villa 14, Palm Meadows, Whitefield, Bengaluru 560066}}.",
    ),
    ("en", "The camp is at {{ADDRESS:Govt. School, Ward 11, Bhuj, Kutch 370001}} this weekend."),
)
# Written in Stage 7 after the fine-tuning templates (eval/finetune/make_data.py) and before
# any fine-tuned model existed: names outside the generator's lists, organisations in new
# styles, and role words the training templates do not use. The clean check for PERSON/ORG.
BLIND: tuple[tuple[str, str], ...] = (
    ("en", "The plumber said {{PERSON:Tenzin Dorji}} will come on Monday instead."),
    (
        "en",
        "My neighbour asked whether {{PERSON:Chinmayi}} still teaches at {{ORG:Sunrise Montessori}}.",
    ),
    ("en", "Reception will hand the parcel to {{PERSON:Wasim}} or the watchman."),
    ("en", "Please ask the principal to sign {{PERSON:Ishita Bhatt}}'s transfer certificate."),
    ("en", "The society secretary forwarded a notice from {{ORG:Hazarika Diagnostics}}."),
    ("en", "Ma'am, {{PERSON:Ritwik Barua}} from Accounts wants the vendor's invoice by noon."),
    ("en", "{{PERSON:Nandini Sengupta}} left {{ORG:Brahmaputra Tea Estates}} after twelve years."),
    ("en", "The driver dropped {{PERSON:Mr. Thirumalai}} at the airport at six."),
    (
        "en",
        "Order the cake from {{ORG:Lobo & Sons Bakery}} and send the bill to {{PERSON:Vidyut Lobo}}.",
    ),
    ("en", "Our auditor, {{PERSON:Hemant Tiwari}}, flagged two entries from last quarter."),
    ("en", "The court clerk told {{PERSON:Benazir Nongrum}} to come back with the affidavit."),
    ("en", "Can the guard let {{PERSON:Pemba Sherpa}} in? He is my cousin."),
    ("en", "{{ORG:Kalita Agro Traders}} wants {{PERSON:Bhupen Kalita}} to renew the licence."),
    ("en", "The tutor says {{PERSON:Dhruv}} needs more practice with fractions."),
    ("en", "Write a thank-you note to {{PERSON:Revathi Narayanan}} for organising the camp."),
    ("en", "The caretaker of the temple and the priest both know {{PERSON:Elango}}."),
    ("hinglish", "Chacha bol rahe the {{PERSON:Prabhjot}} ki shaadi December mein hai."),
    ("hinglish", "Mausi ko bolo {{PERSON:Kunal Thakkar}} ka number de de."),
    ("hinglish", "Beta, {{PERSON:Anirban}} ko bolo homework bhej de."),
    ("hinglish", "Guruji ne kaha {{PERSON:Yashoda Pinto}} ka admission ho jayega."),
    ("hinglish", "Driver bhaiya {{PERSON:Sukhwinder}} ko station se le aana."),
    ("hinglish", "Watchman ne bola {{ORG:Rathod Logistics}} ka truck kal aayega."),
    ("hinglish", "Society wale {{PERSON:Mahalakshmi}} aunty se maintenance maang rahe hain."),
    (
        "hinglish",
        "Vendor ne {{ORG:Gowda Electricals}} ka quotation bheja, {{PERSON:Manjula Gowda}} se confirm karo.",
    ),
    ("hinglish", "Principal sir ne {{PERSON:Gayatri}} ko prize diya."),
    ("hi", "चाचा जी ने कहा कि {{PERSON:तेनज़िन}} कल आएगा।"),
    ("hi", "मौसी को बताओ कि {{PERSON:कमिनी बोरठाकुर}} का फ़ोन आया था।"),
    ("hi", "प्रिंसिपल साहब ने {{PERSON:हेमंत तिवारी}} को बुलाया है।"),
    ("hi", "{{ORG:ब्रह्मपुत्र टी एस्टेट्स}} ने {{PERSON:अनिर्बान दासगुप्ता}} को नौकरी दी।"),
    ("hi", "ड्राइवर से कहो कि {{PERSON:रुस्तम ईरानी}} को होटल छोड़ दे।"),
)
_GOLD = re.compile(r"\{\{([A-Z_]+):(.+?)\}\}")


def handwritten(sentences=None, prefix: str = "w") -> list[Sample]:
    """Samples from hand-marked sentences (``HANDWRITTEN`` by default)."""
    out = []
    for i, (lang, marked) in enumerate(HANDWRITTEN if sentences is None else sentences):
        text, spans, pos, last = [], [], 0, 0
        for m in _GOLD.finditer(marked):
            text.append(marked[last : m.start()])
            pos += m.start() - last
            spans.append(GoldSpan(m.group(1), pos, pos + len(m.group(2)), m.group(2)))
            text.append(m.group(2))
            pos += len(m.group(2))
            last = m.end()
        text.append(marked[last:])
        out.append(Sample("".join(text), tuple(spans), (), lang, f"{prefix}_{i:02d}"))
    return out


def build(n: int) -> list[tuple[str, Sample]]:
    """``n`` samples per generated split, dev first, then the hand-written split."""
    out = []
    for split, templates in (("dev", TEMPLATES), ("heldout", HELDOUT)):
        out += [(split, s) for s in SyntheticCorpus(SEEDS[split], templates).samples(n)]
    out += [("handwritten", s) for s in handwritten()]
    return out + [("blind", s) for s in handwritten(BLIND, "b")]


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
    splits = ("dev", "heldout", "handwritten", "blind")
    gold = {sp: Counter(g.type for s_, s in rows if s_ == sp for g in s.spans) for sp in splits}
    decoys = {sp: Counter(d.type for s_, s in rows if s_ == sp for d in s.decoys) for sp in splits}
    samples = {sp: Counter(s.lang for s_, s in rows if s_ == sp) for sp in splits}
    lines = [
        "# Synthetic test set",
        "",
        "Written by `python eval/build_testset.py`. Fake values only. `dev` uses the templates",
        "SHOJI was developed against; `heldout` uses templates written only for evaluation;",
        "`handwritten` is 36 hand-written sentences in address styles the generator lacks;",
        "`blind` is 30 hand-written sentences of names, organisations and role-word traps,",
        "written before any fine-tuned model existed.",
        "",
        "| | dev | heldout | handwritten | blind |",
        "| --- | ---: | ---: | ---: | ---: |",
        f"| templates | {len(TEMPLATES)} | {len(HELDOUT)} | {len(HANDWRITTEN)} sentences | "
        f"{len(BLIND)} sentences |",
    ]

    def row(label, counts, key):
        return f"| {label} | " + " | ".join(str(counts[sp][key]) for sp in splits) + " |"

    for lang in ("en", "hinglish", "hi"):
        lines.append(row(f"samples ({lang})", samples, lang))
    head = "| dev | heldout | handwritten | blind |"
    lines += ["", f"| gold type {head}", "| --- | ---: | ---: | ---: | ---: |"]
    for t in sorted(set().union(*gold.values())):
        lines.append(row(t, gold, t))
    lines += ["", f"| decoy (must not be reported) {head}", "| --- | ---: | ---: | ---: | ---: |"]
    for t in sorted(set().union(*decoys.values())):
        lines.append(row(t, decoys, t))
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
