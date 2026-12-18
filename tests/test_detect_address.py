"""The PIN-anchored Indian address recognizer."""

import pytest

from shoji.detect import EntityType, detect
from shoji.detect.recognizers import AddressRecognizer


def found(text: str) -> list[str]:
    return [e.text for e in AddressRecognizer().analyze(text)]


@pytest.mark.parametrize(
    ("text", "address"),
    [
        (
            "Deliver to House No. 62, Green Park Society, Anna Nagar, Chennai, Tamil Nadu-600238 "
            "after 6.",
            "House No. 62, Green Park Society, Anna Nagar, Chennai, Tamil Nadu-600238",
        ),
        (
            "Update my KYC address to #45, Brigade Road, Shivajinagar, Bengaluru 560001.",
            "#45, Brigade Road, Shivajinagar, Bengaluru 560001",
        ),
        ("Parcel Anna Nagar, Chennai - 600238 pe bhejna.", "Anna Nagar, Chennai - 600238"),
        ("Moved to Plot 12, MIDC, Pune - 411 019 last week.", "Plot 12, MIDC, Pune - 411 019"),
        ("नया पता मकान नं. 63, स्टेशन रोड, भोपाल 462001 है।", "मकान नं. 63, स्टेशन रोड, भोपाल 462001"),
        (
            "unko B-12, Lotus Towers, Aliganj, Lucknow, Uttar Pradesh 226690 wale ghar bhej do",
            "B-12, Lotus Towers, Aliganj, Lucknow, Uttar Pradesh 226690",
        ),
    ],
)
def test_finds_addresses_ending_in_a_pin(text, address):
    assert found(text) == [address]


@pytest.mark.parametrize(
    "text",
    [
        "Your OTP is 482913, do not share it.",
        "Invoice no. 560034 totals Rs 4,999.",
        "Ship to Pune 411001 please.",  # a city and a PIN alone are too little
        "Order 946632167148 ka refund chahiye.",  # 12 digits, not a PIN
        "Call 98765 43210 after 5.",
        "Rs 1,23,456 including GST.",
        "Our Pune office is closed on Friday.",
    ],
)
def test_ignores_numbers_that_are_not_pins(text):
    assert found(text) == []


def test_a_recipient_before_the_address_is_not_part_of_it():
    assert found("Ship to Anjali Patel, Flat 1307, Ganga Niwas, Behala, Kolkata 700981.") == [
        "Flat 1307, Ganga Niwas, Behala, Kolkata 700981"
    ]
    assert found("Please ship it to Suresh Ghosh, Zoo Road, Guwahati - 781511.") == [
        "Zoo Road, Guwahati - 781511"
    ]
    assert found("Send to Pawar, Kakkanad, Kochi 682752.") == ["Kakkanad, Kochi 682752"]


def test_a_phone_after_the_pin_stays_a_phone():
    text = "Flat 2, MG Road, Pune 411038, ph 98765 43210"
    assert [(e.type, e.text) for e in detect(text)] == [
        (EntityType.ADDRESS, "Flat 2, MG Road, Pune 411038"),
        (EntityType.PHONE, "98765 43210"),
    ]


def test_scores_reflect_the_anchor():
    unit, parts = AddressRecognizer().analyze(
        "To Flat 2, MG Road, Pune 411038 and Anna Nagar, Chennai 600040."
    )
    assert unit.score == AddressRecognizer.UNIT_SCORE
    assert parts.score == AddressRecognizer.PARTS_SCORE
