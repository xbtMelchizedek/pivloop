"""Spend guard: the one choke point every model call passes through before it is sent.

Invariants (each has a test in tests/test_spend.py):
  S1  a paid route is refused unless BOTH a per-run and a daily USD cap are set
  S2  before a paid call: spent_run + worst_case <= run cap and spent_today + worst_case <= day cap, else SpendCapError
  S3  worst_case uses the pinned list price of the model; an unpriced paid model is refused (fail closed)
  S4  after the call, the actual charge (provider-reported USD, else worst case) is appended to the day ledger,
      including calls that errored, so a flaky upstream can't spend past the cap by retrying
Worst case = (request bytes as an upper bound on input tokens + max_tokens) x list price. A token is at
least one byte for every tokenizer we know of, so bytes over-count input tokens: the cap errs safe.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from importlib import resources
from zoneinfo import ZoneInfo

from .config import Route, Spend
from .errors import SpendCapError

DAY_TZ = ZoneInfo(os.environ.get("PIVLOOP_DAY_TZ", "America/New_York"))
M = Decimal(1_000_000)


@lru_cache(maxsize=None)
def prices() -> dict:
    return json.loads(resources.files("pivloop").joinpath("data", "prices.json").read_text())


def price_row(model: str) -> dict | None:
    m = model.strip().lower()
    for r in prices()["rows"]:
        if r["model"] == m:
            return r
    return None


def worst_case_usd(model: str, request_bytes: int, max_tokens: int) -> Decimal | None:
    row = price_row(model)
    if row is None:
        return None
    return (Decimal(row["in_per_1m_usd"]) * request_bytes + Decimal(row["out_per_1m_usd"]) * max_tokens) / M


def _fmt(d: Decimal) -> str:
    return format(d.quantize(Decimal("0.000001")).normalize(), "f")


class Guard:
    def __init__(self, spend: Spend, run_id: str, clock=time.time):
        self.spend, self.run_id, self.clock = spend, run_id, clock
        self.run_spent = Decimal(0)

    def _today(self) -> str:
        return datetime.fromtimestamp(self.clock(), DAY_TZ).date().isoformat()

    def day_spent(self) -> Decimal:
        p, today, tot = self.spend.ledger, self._today(), Decimal(0)
        if not p.exists():
            return tot
        for line in p.read_text().splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if row["day"] == today:
                    tot += Decimal(row["usd"])
            except (ValueError, KeyError, ArithmeticError):
                # A corrupt ledger must not read as "nothing spent" (fail closed).
                raise SpendCapError("ledger", None, "unknown", "unknown") from None
        return tot

    def before(self, route: Route, model: str, request_bytes: int, max_tokens: int) -> Decimal:
        """Return the worst-case USD for this call, or raise. Free routes return 0 and are never blocked."""
        if not route.paid:
            return Decimal(0)
        s = self.spend
        if s.max_usd_per_run is None or s.max_usd_per_day is None:  # S1
            raise SpendCapError("max_usd_per_run+max_usd_per_day", None, _fmt(self.run_spent), "n/a (paid route, caps unset)")
        wc = worst_case_usd(model, request_bytes, max_tokens)
        if wc is None:  # S3
            raise SpendCapError("price", None, _fmt(self.run_spent), f"unknown (model {model!r} not in pinned price table)")
        if self.run_spent + wc > s.max_usd_per_run:  # S2
            raise SpendCapError("max_usd_per_run", _fmt(s.max_usd_per_run), _fmt(self.run_spent), _fmt(wc))
        day = self.day_spent()
        if day + wc > s.max_usd_per_day:
            raise SpendCapError("max_usd_per_day", _fmt(s.max_usd_per_day), _fmt(day), _fmt(wc))
        return wc

    def after(self, route: Route, model: str, worst_case: Decimal, reported_usd: str | None, record_id: str | None) -> Decimal:
        if not route.paid:
            return Decimal(0)
        charged = Decimal(reported_usd) if reported_usd is not None else worst_case  # S4: unknown = assume worst
        self.run_spent += charged
        p = self.spend.ledger
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        basis = "provider-reported" if reported_usd is not None else "worst-case"
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps({"day": self._today(), "ts": int(self.clock()), "run": self.run_id, "route": route.name,
                                "model": model, "usd": _fmt(charged), "basis": basis, "record": record_id}, sort_keys=True) + "\n")
        return charged
