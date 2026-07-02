"""Clock-drift monitor: local clock vs exchange server time (implementation.md §5, §16).

Exchanges reject signed requests whose timestamp falls outside their receive
window — clock drift is a real outage. chrony/NTP keeps the OS clock right;
this module verifies it against the venues that actually judge us.

Stdlib-only on purpose: scripts/verify_venues.py imports this before any
dependency is installed.
"""

from __future__ import annotations

import json
import time
import urllib.request

# Alert well before Binance's default 5000 ms recvWindow becomes a problem.
DRIFT_ALERT_MS = 500

TIME_ENDPOINTS = {
    "binance": (
        "https://api.binance.com/api/v3/time",
        lambda d: int(d["serverTime"]),
    ),
    "bybit": (
        "https://api.bybit.com/v5/market/time",
        lambda d: int(d["result"]["timeNano"]) // 1_000_000,
    ),
}


def measure_drift_ms(venue: str, timeout: float = 5.0) -> int:
    """Return local-minus-server clock offset in ms (positive = we run fast).

    Midpoint of the request round-trip approximates the moment the server
    stamped its reply, assuming symmetric network latency.
    """
    url, extract = TIME_ENDPOINTS[venue]
    t0 = time.time()
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        payload = json.load(resp)
    t1 = time.time()
    local_mid_ms = int((t0 + t1) / 2 * 1000)
    return local_mid_ms - extract(payload)
