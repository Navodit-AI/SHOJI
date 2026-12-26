"""Indian postal addresses, anchored on the 6-digit PIN code.

An Indian postal address almost always ends with a PIN code: six digits, the first 1-8,
sometimes written ``411 038`` or after ``-``. The NER model misses many addresses (Stage 6:
ADDRESS F1 0.53), but the PIN is a structured anchor a rule can use.

From each PIN the recognizer walks back over comma-separated parts that look like address
parts: short, with no sentence break and no ordinary lowercase words ("to", "pe", "ko"),
apart from address vocabulary ("road", "nagar", "near", ...). The first part is trimmed to
start at a unit marker (``Flat``, ``House No.``, ``Plot``, ``#12``, ``A-12``, ``मकान नं.``)
or else after the last ordinary word. An address needs at least two parts or a unit
marker, so "OTP 482913" and a bare "Pune 411001" are not addresses.

What it cannot see: an address with no PIN code. Those are left to the NER model.
"""

import re
from collections.abc import Iterator

from shoji.detect.entity import Entity, EntityType
from shoji.detect.recognizer import Recognizer

# PIN, optionally introduced by a separator or "PIN"; not part of a longer number.
_PIN = re.compile(
    r"(?<![0-9A-Za-z])(?:(?:PIN|Pin|Pincode|PIN Code|Pin Code)[ :-]*)?"
    r"(?P<pin>[1-8][0-9]{2} ?[0-9]{3})(?![0-9A-Za-z]| ?[0-9])"
)
# Where the address can start inside its first part.
_UNIT = re.compile(
    r"(?:\b(?:Flat|House|H\.? ?No|Plot|Door|Shop|Room|Block|Quarter|Qtr|Bungalow|Villa|"
    r"Apartment|Apt|Building|Bldg|Floor|Survey|Khasra|Ward|Gali|Plot No|C/o|S/o|D/o|W/o)\b"
    r"|#\s?[0-9]|\b[A-Z]-?[0-9]{1,4}\b|\b[0-9]{1,4}[A-Z]?/[0-9]{1,4}\b"
    r"|मकान|फ्लैट|प्लॉट|गली|वार्ड)"
)
# Unit markers that begin an address, unlike "Ward", "Block" or "C/o", which can follow
# or precede more of it.
_PRIMARY_UNIT = re.compile(
    r"(?:(?:Flat|House|H\.? ?No|Plot|Door|Shop|Room|Quarter|Qtr|Bungalow|Villa)\b"
    r"|#\s?[0-9]|[A-Z]-?[0-9]{1,4}\b|[0-9]{1,4}[A-Z]?/[0-9]{1,4}\b|मकान|फ्लैट|प्लॉट)"
)
# Indian states and union territories, with common short forms.
_STATE = re.compile(
    r"Andhra Pradesh|Arunachal Pradesh|Assam|Bihar|Chhattisgarh|Goa|Gujarat|Haryana|"
    r"Himachal Pradesh|Jharkhand|Karnataka|Kerala|Madhya Pradesh|Maharashtra|Manipur|"
    r"Meghalaya|Mizoram|Nagaland|Odisha|Orissa|Punjab|Rajasthan|Sikkim|Tamil Nadu|Telangana|"
    r"Tripura|Uttar Pradesh|Uttarakhand|West Bengal|Delhi|New Delhi|NCT of Delhi|"
    r"Jammu and Kashmir|Jammu & Kashmir|J&K|Ladakh|Puducherry|Pondicherry|Chandigarh|"
    r"Lakshadweep|Andaman and Nicobar Islands|Dadra and Nagar Haveli and Daman and Diu|"
    r"AP|UP|MP|HP|TN|WB|UK|KA|MH|GJ|RJ|TS|"
    r"आंध्र प्रदेश|असम|बिहार|छत्तीसगढ़|गुजरात|हरियाणा|हिमाचल प्रदेश|झारखंड|कर्नाटक|केरल|"
    r"मध्य प्रदेश|महाराष्ट्र|ओडिशा|पंजाब|राजस्थान|तमिलनाडु|तेलंगाना|उत्तर प्रदेश|उत्तराखंड|"
    r"पश्चिम बंगाल|दिल्ली",
    re.IGNORECASE,
)
# Two or three capitalised words: the shape of a name (vocabulary checked separately).
_NAME_LIKE = re.compile(r"[A-Z][a-z]+(?: [A-Z][a-z]+){1,2}")
# Lowercase words allowed inside an address part.
_ADDRESS_WORDS = frozenset(
    "road rd street st lane marg path nagar colony sector phase block cross main floor "
    "near opp opposite behind beside next above below no nos wing tower towers society "
    "layout extension extn enclave vihar puram pur ganj bagh chowk bazar bazaar market "
    "east west north south of the po ps dist district tehsil taluk village vill post "
    "via house flat plot apartment apartments complex residency heights park garden "
    "gardens estate area industrial city town".split()
)
# A word that labels a number as something other than an address.
_NUMBER_LABELS = re.compile(
    r"\b(?:otp|code|id|ref|no|number|order|txn|ticket|invoice|pnr|awb|utr|amount|rs|inr|"
    r"pin|account|a/c|acct|emp|roll|reg)\.?\s*[:#-]?\s*$",
    re.IGNORECASE,
)
_WORD = re.compile(r"[^\s,]+")
_ABBREV = re.compile(r"(?:No|no|नं|St|Rd|Nos)$")
_MAX_PARTS = 7
_MAX_PART_CHARS = 48
_MAX_PART_WORDS = 6


def _ordinary(word: str) -> bool:
    """A lowercase Latin word that is not address vocabulary ("to", "pe", "deliver")."""
    w = word.strip(".:;()'\"")
    return w.isascii() and w.isalpha() and w.islower() and w not in _ADDRESS_WORDS


def _name_like(part: str) -> bool:
    part = part.strip(" ,-–")
    return _NAME_LIKE.fullmatch(part) is not None and not any(
        w.lower() in _ADDRESS_WORDS for w in part.split()
    )


def _first_part_start(text: str, start: int, end: int) -> int | None:
    """Where the address starts inside its earliest part ``text[start:end]``, or None.

    At the first unit marker after the last ordinary word ("Deliver to House No. 62"
    starts at "House"); with no marker, after the last ordinary word and any leading
    filler ("Parcel Anna Nagar" starts at "Anna").
    """
    part = text[start:end]
    words = list(_WORD.finditer(part))
    ordinary = [w for w in words if _ordinary(w.group())]
    after = ordinary[-1].end() if ordinary else 0
    unit = next((m for m in _UNIT.finditer(part) if m.start() >= after), None)
    if unit is not None:
        return start + unit.start()
    rest = [w for w in words if w.start() >= after]
    while rest and rest[0].group().strip(".:").lower() in _LEAD_WORDS:
        rest = rest[1:]
    return start + rest[0].start() if rest else None


_LEAD_WORDS = frozenset(
    "deliver send ship parcel address new my our his her their the please kindly to at "
    "from courier post hum mera meri humara hamara naya nayi".split()
)


class AddressRecognizer(Recognizer):
    name = "address_in"
    entity_types = frozenset({EntityType.ADDRESS})

    UNIT_SCORE = 0.8  # a unit marker and a PIN: unmistakable
    PARTS_SCORE = 0.65  # several address-like parts ending in a PIN

    def analyze(self, text: str) -> Iterator[Entity]:
        previous = 0  # an address never runs back past an earlier PIN
        for m in _PIN.finditer(text):
            entity = self._address_ending_at(text, m.start(), m.end("pin"), previous)
            if entity is not None:
                yield entity
            previous = m.end()

    def _address_ending_at(
        self, text: str, pin_start: int, end: int, previous: int
    ) -> Entity | None:
        # Parts are separated by commas; the PIN's own part is the text before it.
        boundary = max(text.rfind(c, 0, pin_start) for c in ".!?;:\n।|()")
        # "No." and "नं." end in a dot but do not end a sentence.
        while boundary > 0 and _ABBREV.search(text[max(0, boundary - 3) : boundary]):
            boundary = max(text.rfind(c, 0, boundary) for c in ".!?;:\n।|()")
        floor = max(boundary + 1, previous)
        cuts = [floor] + [i + 1 for i in range(floor, pin_start) if text[i] == ","] + [pin_start]
        parts = list(zip(cuts[:-1], cuts[1:], strict=True))
        if _NUMBER_LABELS.search(text[parts[-1][0] : pin_start]):
            return None
        # Walk back over address-like parts, newest first; the earliest is trimmed.
        reach = parts[-_MAX_PARTS:]
        anchored = any(_PRIMARY_UNIT.search(text[a:b]) for a, b in reach)
        state_last = _STATE.fullmatch(text[parts[-1][0] : pin_start].strip(" ,-–")) is not None
        taken: list[tuple[int, int]] = []
        for a, b in reversed(parts):
            # With no unit marker to start from, a name-shaped part two or more parts
            # before the PIN is the recipient ("Suresh Ghosh, Zoo Road, Guwahati 781511").
            if not anchored and len(taken) >= 2 and _name_like(text[a:b]):
                break
            # With no unit marker, "Locality, City PIN" or "Locality, City, State PIN" at
            # most: a bare word before that may be a name ("Murugan, Rohini, New Delhi").
            if not anchored and len(taken) == (3 if state_last else 2):
                break
            chunk = text[a:b].strip(" ,-–")
            words = chunk.split()
            clean = (
                len(chunk) <= _MAX_PART_CHARS
                and len(words) <= _MAX_PART_WORDS
                and not any(_ordinary(w) for w in words)
            )
            taken.append((a, b))
            # "Flat 12" or "House No. 62" begins an address: what comes before it is a
            # recipient ("Anjali Patel, Flat 1307, ..."), not more address.
            if not clean or len(taken) == _MAX_PARTS or _PRIMARY_UNIT.match(chunk):
                break
        a, b = taken.pop()
        start = _first_part_start(text, a, b)
        if (
            start is not None
            and text[start:b].strip(" ,-–")
            and not (not anchored and len(taken) >= 2 and _name_like(text[start:b]))
        ):
            taken.append((start, b))
        if not taken:
            return None
        start = taken[-1][0]
        while start < pin_start and text[start] in " ,-–":
            start += 1
        span = text[start:end]
        has_unit = _UNIT.search(span) is not None
        n_parts = sum(1 for a, b in taken if text[a:b].strip(" ,-–"))
        if not has_unit and n_parts < 2:
            return None
        score = self.UNIT_SCORE if has_unit else self.PARTS_SCORE
        return Entity(EntityType.ADDRESS, start, end, span, score, self.name)
