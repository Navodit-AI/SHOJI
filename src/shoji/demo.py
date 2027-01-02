"""Public demo mode (``SHOJI_DEMO=true``): what a shared, free-tier deployment allows.

- The proxy endpoint (``/v1/chat/completions``) is off, so the demo's provider key can't
  be used as a free open proxy.
- The playground detects and redacts any text, but sends text to the LLM only when it is
  one of ``SAMPLES`` (synthetic values only), with the default model, and within rate
  limits per client IP and overall.

``SAMPLES`` must match ``dashboard/src/samples.ts`` (a test checks this).
"""

import time
from collections import defaultdict, deque
from collections.abc import Callable

from fastapi import Request

# Synthetic: the Aadhaar passes the Verhoeff check and the card is a standard test number,
# but no value belongs to anyone.
SAMPLES: tuple[str, ...] = (
    "Write a two-line payment reminder for customer PAN ABCPD1234F (Aadhaar 2345 6789 0124). "
    "Ask them to pay via UPI to shop@okaxis or call +91 98765 43210.",
    "Write a short delivery note from Kavya Textiles Pvt Ltd to Aarav Dutta at Flat 12, "
    "Shanti Apartments, MG Road, Pune 411001. Ask him to call 98765 43210 if no one is home.",
    "Mera naam Priya Iyer hai, mera UPI priya.iyer@ybl hai aur card 4111 1111 1111 1111 "
    "se payment fail ho gaya. Refund kab aayega? Email: priya.iyer@example.com",
    "Draft an invoice email for GSTIN 27ABCPD1234F1ZC, bank IFSC HDFC0001234, "
    "contact rahul.sharma@example.com. Order 234567890123 is not an Aadhaar.",
)


def is_sample(text: str) -> bool:
    return text.strip() in SAMPLES


def client_ip(request: Request) -> str:
    """The caller's address. Behind a proxy (Render, Hugging Face Spaces) that is the first entry of
    X-Forwarded-For; spoofing it only moves a caller into another per-IP bucket, and the
    global limit still holds."""
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",")[0].strip()
    return first or (request.client.host if request.client else "unknown")


class RateLimiter:
    """Sliding-window limits: at most ``per_key`` events per key in ``key_window`` seconds,
    and at most ``total`` events overall in ``total_window`` seconds. In memory, so the
    limits reset when the process restarts, which is fine for one demo instance."""

    def __init__(
        self,
        per_key: int,
        key_window: float,
        total: int,
        total_window: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.per_key, self.key_window = per_key, key_window
        self.total, self.total_window = total, total_window
        self.clock = clock
        self._keys: dict[str, deque[float]] = defaultdict(deque)
        self._all: deque[float] = deque()

    @staticmethod
    def _trim(events: deque[float], now: float, window: float) -> None:
        while events and events[0] <= now - window:
            events.popleft()

    def allow(self, key: str) -> bool:
        """Record an event for ``key`` and return True, or return False if over a limit."""
        now = self.clock()
        events = self._keys[key]
        self._trim(events, now, self.key_window)
        self._trim(self._all, now, self.total_window)
        if len(events) >= self.per_key or len(self._all) >= self.total:
            if not events:
                del self._keys[key]
            return False
        events.append(now)
        self._all.append(now)
        return True
