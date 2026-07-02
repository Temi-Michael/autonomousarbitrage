#!/usr/bin/env python3
"""Phase 1 gate: verify venue connectivity, clock drift, and market filters.

One-shot, public endpoints only — no API keys, nothing at risk. Stdlib only so
it runs before `pip install`. Checks (implementation.md §15 Phase 1):

  1. REST reachability + round-trip latency for Binance and Bybit
  2. Local clock drift vs each venue's server time (signature safety, §5)
  3. Market filters for every pair our starting universe needs (§17 D6):
     status, tick size, step size, min notional — the numbers §12.3's
     precision-cascade and min-notional pre-checks depend on
  4. Live BTC/USDT price on both venues + the cross-venue gap, as a sanity
     check that the cross-exchange shadow feed compares like with like

Exit code 0 = all green, 1 = something needs attention before Phase 2.

Usage: python3 scripts/verify_venues.py
"""

from __future__ import annotations

import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from arb.util.clock import DRIFT_ALERT_MS, measure_drift_ms  # noqa: E402

# Starting universe (config/settings.yaml): three Binance triangles + one cross pair.
BINANCE_SYMBOLS = ["BTCUSDT", "ETHUSDT", "ETHBTC", "SOLUSDT", "SOLBTC", "SOLETH"]
BYBIT_SYMBOLS = ["BTCUSDT"]

failures: list[str] = []


def fail(msg: str) -> None:
    failures.append(msg)
    print(f"  ✗ {msg}")


def ok(msg: str) -> None:
    print(f"  ✓ {msg}")


def get_json(url: str, timeout: float = 10.0) -> tuple[dict, float]:
    """Fetch JSON, returning (payload, round_trip_ms)."""
    t0 = time.time()
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        payload = json.load(resp)
    return payload, (time.time() - t0) * 1000


def check_reachability_and_clock(venue: str, ping_url: str) -> None:
    print(f"\n[{venue}] reachability + clock")
    try:
        _, rtt = get_json(ping_url)
        ok(f"REST reachable, round-trip {rtt:.0f} ms")
    except Exception as e:
        fail(f"REST unreachable: {e}")
        return
    try:
        drift = measure_drift_ms(venue)
        if abs(drift) <= DRIFT_ALERT_MS:
            ok(f"clock drift {drift:+d} ms (alert threshold ±{DRIFT_ALERT_MS} ms)")
        else:
            fail(f"clock drift {drift:+d} ms exceeds ±{DRIFT_ALERT_MS} ms — fix NTP before signing requests")
    except Exception as e:
        fail(f"clock check failed: {e}")


def check_binance_filters() -> None:
    print("\n[binance] market filters for triangle universe")
    symbols_param = urllib.parse.quote(json.dumps(BINANCE_SYMBOLS, separators=(",", ":")))
    url = f"https://api.binance.com/api/v3/exchangeInfo?symbols={symbols_param}"
    try:
        payload, _ = get_json(url)
    except Exception as e:
        fail(f"exchangeInfo failed: {e}")
        return
    found = {s["symbol"]: s for s in payload.get("symbols", [])}
    for sym in BINANCE_SYMBOLS:
        info = found.get(sym)
        if info is None:
            fail(f"{sym}: NOT LISTED — triangle set in config/settings.yaml needs revising (D6)")
            continue
        if info["status"] != "TRADING":
            fail(f"{sym}: status {info['status']} (not TRADING)")
            continue
        filters = {f["filterType"]: f for f in info["filters"]}
        tick = filters.get("PRICE_FILTER", {}).get("tickSize", "?")
        step = filters.get("LOT_SIZE", {}).get("stepSize", "?")
        min_notional = filters.get("NOTIONAL", {}).get("minNotional") or filters.get(
            "MIN_NOTIONAL", {}
        ).get("minNotional", "?")
        ok(f"{sym}: TRADING  tick={tick}  step={step}  minNotional={min_notional} {info['quoteAsset']}")


def check_bybit_filters() -> None:
    print("\n[bybit] market filters for cross pair")
    for sym in BYBIT_SYMBOLS:
        url = f"https://api.bybit.com/v5/market/instruments-info?category=spot&symbol={sym}"
        try:
            payload, _ = get_json(url)
            items = payload["result"]["list"]
        except Exception as e:
            fail(f"{sym}: instruments-info failed: {e}")
            continue
        if not items:
            fail(f"{sym}: NOT LISTED on Bybit spot")
            continue
        info = items[0]
        if info["status"] != "Trading":
            fail(f"{sym}: status {info['status']} (not Trading)")
            continue
        tick = info["priceFilter"]["tickSize"]
        step = info["lotSizeFilter"]["basePrecision"]
        min_amt = info["lotSizeFilter"]["minOrderAmt"]
        ok(f"{sym}: Trading  tick={tick}  step={step}  minOrderAmt={min_amt} USDT")


def check_cross_price_sanity() -> None:
    print("\n[cross] BTC/USDT live gap (same-quote rule §13.1 — USDT vs USDT)")
    try:
        b, _ = get_json("https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT")
        binance_px = float(b["price"])
        y, _ = get_json("https://api.bybit.com/v5/market/tickers?category=spot&symbol=BTCUSDT")
        bybit_px = float(y["result"]["list"][0]["lastPrice"])
    except Exception as e:
        fail(f"price fetch failed: {e}")
        return
    gap_pct = abs(binance_px - bybit_px) / min(binance_px, bybit_px) * 100
    ok(f"Binance {binance_px:,.2f} USDT  vs  Bybit {bybit_px:,.2f} USDT  → gap {gap_pct:.4f}%")
    print("    (informational — one sample; the shadow run measures the distribution)")


def main() -> int:
    print("verify_venues — Phase 1 connectivity check (public endpoints, no keys)")
    check_reachability_and_clock("binance", "https://api.binance.com/api/v3/ping")
    check_reachability_and_clock("bybit", "https://api.bybit.com/v5/market/time")
    check_binance_filters()
    check_bybit_filters()
    check_cross_price_sanity()
    print()
    if failures:
        print(f"RESULT: {len(failures)} check(s) failed — resolve before Phase 2:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("RESULT: all checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
