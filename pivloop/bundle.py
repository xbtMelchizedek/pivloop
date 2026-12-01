"""Proofroute-compatible bundle: one {job, bid, receipt, verdict} row per task, readable by
`proofroute verify-runs` and `proofroute board` (proofroute v0.1.0 schema, unchanged).

- job: the planner's tests are the visible suite, the task's hidden tests are the hidden suite, the target
  starts as the NotImplementedError stub, and suite_sha256 commits to both suites.
- bid/receipt: signed by the implementer's provider key; the receipt embeds the final implementer aimeter record.
  Price is USDC-sim 0: v0 moves no money. Real USD, when a paid route reports it, lives in receipt.meter.cost.usd.
- verdict: proofroute's own verifier re-runs visible + hidden tests from scratch (an independent second check of
  the loop's own result) and the verifier key signs it. A task counts as passing only if this verdict passes.
"""
from __future__ import annotations

import secrets
import time

from proofroute import canon, schema
from proofroute import verifier as prv

from . import prompts
from .loop import Outcome

VENUE = {"openai": "openai-compatible", "mock": "mock", "cli": "local"}


def venue_for(route) -> str:
    if route.kind == "openai" and not route.paid:
        return "local"
    return VENUE[route.kind]


def row(o: Outcome, route, poster, provider, verifier_key, timeout_s: int, allow_unsandboxed: bool) -> dict | None:
    t = o.task
    if not o.tests or o.final_record is None:
        return None  # nothing was built; there is no result to bind a receipt to
    now = int(time.time() * 1000)
    visible = {prompts.SPEC_TESTS: o.tests}
    job = schema.sign("job", {
        "v": "proofroute.job/0", "type": "code-fix/python-pytest", "poster": poster.did, "nonce": secrets.randbelow(2**53),
        "created_ms": now, "deadline_ms": now + 3_600_000,
        "task": {"instructions": t.prompt[:4000], "target": t.target, "files": {t.target: prompts.STUB}, "visible_tests": visible},
        "bar": {"kind": "pytest-all-pass", "suite_sha256": schema.suite_sha256(visible, t.hidden), "baseline_must_fail": True,
                "timeout_s": timeout_s},
        "max_price": {"asset": "USDC-sim", "amount": "0"},
    }, poster)
    venue, model = venue_for(route), o.final_record["model"][:120]
    bid = schema.sign("bid", {"v": "proofroute.bid/0", "job": job["id"], "provider": provider.did, "venue": venue, "model": model,
                              "price": {"asset": "USDC-sim", "amount": "0"}, "expires_ms": now + 600_000, "created_ms": now}, provider)
    receipt = schema.sign("receipt", {
        "v": "proofroute.receipt/0", "job": job["id"], "bid": bid["id"], "provider": provider.did, "venue": venue, "model": model,
        "result_sha256": canon.digest("result", {"target": t.target, "text": o.candidate}), "meter": o.final_record,
        "cost": {"price": {"asset": "USDC-sim", "amount": "0"}, "basis": "bid" if route.paid else "self-hosted"},
        "rail": {"kind": "none"}, "ts_ms": int(time.time() * 1000),
    }, provider)
    v = prv.check(job, t.hidden, o.candidate, allow_unsandboxed=allow_unsandboxed)
    verdict = schema.sign("verdict", {"v": "proofroute.verdict/0", "job": job["id"], "receipt": receipt["id"],
                                      "verifier": verifier_key.did, "suite_sha256": job["bar"]["suite_sha256"],
                                      "ts_ms": int(time.time() * 1000), **v}, verifier_key)
    return {"task_id": t.id, "job": job, "bid": bid, "receipt": receipt, "verdict": verdict, "candidate": o.candidate,
            "hidden": t.hidden}
