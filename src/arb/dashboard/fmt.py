"""Pure formatting helpers for the dashboard — no I/O, unit-tested.

Money values arrive as Decimal from asyncpg and are only *rendered* here;
no arithmetic decisions happen in the dashboard, so there is nothing for
float contamination to corrupt.
"""

from __future__ import annotations

from decimal import Decimal

from rich.text import Text

# An edge this close to zero is "warming up" — worth a different colour so a
# path approaching profitability is visible at a glance before it crosses.
NEAR_ZERO_PCT = Decimal("-0.05")


def fmt_pct(x: Decimal | None, colored: bool = True) -> Text:
    """'-0.2331%' with glanceable colour: green ≥ 0, yellow near, red far."""
    if x is None:
        return Text("—", style="dim")
    s = f"{x:+.4f}%"
    if not colored:
        return Text(s)
    if x >= 0:
        return Text(s, style="bold green")
    if x >= NEAR_ZERO_PCT:
        return Text(s, style="yellow")
    return Text(s, style="red")


def fmt_usd(x: Decimal | None) -> Text:
    return Text("—", style="dim") if x is None else Text(f"${x:,.2f}")


def fmt_age(seconds: float | None) -> str:
    """Humanized age: '4s', '3m12s', '2h05m', '—' when unknown."""
    if seconds is None or seconds < 0:
        return "—"
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s // 3600}h{(s % 3600) // 60:02d}m"


def fmt_lag(lag: dict | None) -> str:
    """'6 / 14 / 19 ms' from a {p50,p95,p99} dict (None while warming up)."""
    if not lag:
        return "warming up"
    return f"{lag['p50']} / {lag['p95']} / {lag['p99']} ms"


def fmt_rejects(rejects: dict | None) -> str:
    """'crossed_book:2 empty_side:1' — or a clean dash for a clean feed."""
    if not rejects:
        return "0"
    return " ".join(f"{k}:{v}" for k, v in sorted(rejects.items()))
