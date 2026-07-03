"""Dashboard formatting helpers — pure functions, the only dashboard logic
worth unit-testing (everything else is SQL + widget plumbing, verified live)."""

from decimal import Decimal

from arb.dashboard.fmt import fmt_age, fmt_lag, fmt_pct, fmt_rejects, fmt_usd

D = Decimal


def test_pct_colors_tell_the_story():
    assert fmt_pct(D("0.15")).style == "bold green"     # profitable
    assert fmt_pct(D("-0.02")).style == "yellow"        # warming up
    assert fmt_pct(D("-0.30")).style == "red"           # far away
    assert str(fmt_pct(D("-0.2331"))) == "-0.2331%"
    assert str(fmt_pct(D("0.15"))) == "+0.1500%"        # sign always shown
    assert str(fmt_pct(None)) == "—"


def test_age_humanizes():
    assert fmt_age(4) == "4s"
    assert fmt_age(192) == "3m12s"
    assert fmt_age(7500) == "2h05m"
    assert fmt_age(None) == "—"
    assert fmt_age(-1) == "—"  # clock skew must never render as garbage


def test_lag_and_rejects():
    assert fmt_lag({"p50": 6, "p95": 14, "p99": 19}) == "6 / 14 / 19 ms"
    assert fmt_lag(None) == "warming up"
    assert fmt_rejects({}) == "0"
    assert fmt_rejects({"empty_side": 1, "crossed_book": 2}) == "crossed_book:2 empty_side:1"


def test_usd():
    assert str(fmt_usd(D("90"))) == "$90.00"
    assert str(fmt_usd(None)) == "—"
