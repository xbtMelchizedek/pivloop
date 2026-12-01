"""The loop: plan -> implement -> verify, at most max_rounds implement/verify rounds, then escalate.

Untrusted code (planner tests, implementer code) only ever runs in a separate process via
proofroute.verifier.run_suite: bubblewrap with no network, a scrubbed env (no API key), rlimits and a timeout.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from proofroute import verifier as prv

from . import prompts
from .config import Config
from .errors import PivError, RouteError, SpendCapError
from .routes import Caller, Reply
from .tasks import Task


@dataclass
class Outcome:
    task: Task
    status: str  # pass | escalated | spend_cap | route_error
    rounds: int = 0
    spec: str = ""
    tests: str = ""
    candidate: str = ""
    failures: str = ""
    review: str = ""
    steps: list[dict] = field(default_factory=list)
    records: list[dict] = field(default_factory=list)
    error: str = ""
    final_record: dict | None = None
    wall_ms: int = 0


def run_tests(cfg: Config, task: Task, code: str, tests: str) -> tuple[bool, str, int, int]:
    """(all_pass, output, passed, failed). A fail-closed reading of pytest's junit report."""
    why = prv.screen(code) if code.strip() else "empty candidate"
    if why:
        return False, f"rejected before running: {why}", 0, 0
    want = prv.expected_tests({prompts.SPEC_TESTS: tests})
    r = prv.run_suite({task.target: code}, {prompts.SPEC_TESTS: tests}, cfg.test_timeout_s, cfg.allow_unsandboxed)
    ok = r.exit_code == 0 and r.passed == want >= 1 and r.failed == 0
    out = r.out if r.exit_code != 124 else f"timeout after {cfg.test_timeout_s}s"
    return ok, out, r.passed, r.failed


class Loop:
    def __init__(self, cfg: Config, caller: Caller, run_id: str):
        self.cfg, self.caller, self.run_id = cfg, caller, run_id

    def _ask(self, o: Outcome, role: str, prompt: str, rnd: int) -> Reply:
        r = self.caller.call(self.cfg.route_for(role), self.cfg.roles[role], prompt,
                             {"run": self.run_id, "task": o.task.id, "round": str(rnd)})
        rec = r.record
        o.records.append(rec)
        o.steps.append({"role": role, "round": rnd, "record": rec["id"], "model": rec["model"], "provider": rec["provider"],
                        "tokens_in": rec["tokens"]["in"], "tokens_out": rec["tokens"]["out"], "latency_ms": rec["latency_ms"],
                        "server_cpu_ms": int(rec["meta"]["server_cpu_ms"]) if "server_cpu_ms" in rec["meta"] else None,
                        "usd": r.usd_charged, "usd_basis": rec["cost"]["basis"]})
        return r

    def run(self, task: Task) -> Outcome:
        o = Outcome(task, "escalated")
        t0 = time.monotonic()
        try:
            self._run(o)
        except SpendCapError as e:
            o.status, o.error = "spend_cap", str(e)
        except RouteError as e:
            o.status, o.error = "route_error", str(e)
        except PivError as e:
            o.status, o.error = "escalated", str(e)
        o.wall_ms = int((time.monotonic() - t0) * 1000)
        return o

    def _plan(self, o: Outcome, feedback: str) -> str:
        """One planner call. Returns '' if the tests are usable, else the reason they are not."""
        r = self._ask(o, "planner", prompts.plan(o.task, feedback, o.tests), o.rounds)
        o.spec, o.tests = prompts.spec_text(r.text), prompts.code_block(r.text)
        why = prompts.check_tests(o.tests, o.task.module)
        if not why:
            ok, _, _, _ = run_tests(self.cfg, o.task, prompts.STUB, o.tests)
            if ok:
                why = "the tests pass against a stub where every call raises NotImplementedError, so they test nothing"
        return why or ""

    def _run(self, o: Outcome) -> None:
        cfg, task = self.cfg, o.task
        replans = cfg.replan_on_bad_tests  # one shared budget: bad first plans and upheld test disputes
        # 1. plan: spec + tests, which must be valid and must FAIL against the stub (else they test nothing)
        fb = self._plan(o, "")
        while fb and replans > 0:
            replans -= 1
            fb = self._plan(o, fb)
        if fb:
            o.status, o.error = "escalated", f"planner tests unusable: {fb}"
            return
        # 2..N: implement -> verify, feeding exact failures back. Total implement rounds <= max_rounds.
        for rnd in range(1, cfg.max_rounds + 1):
            o.rounds = rnd
            r = self._ask(o, "implementer", prompts.implement(task, o.spec, o.tests, o.candidate, o.failures, o.review), rnd)
            o.candidate, o.final_record = prompts.code_block(r.text), r.record
            ok, out, passed, failed = run_tests(cfg, task, o.candidate, o.tests)
            o.failures, o.review = ("" if ok else out), ""
            if ok and cfg.review != "never":
                rv = self._ask(o, "verifier", prompts.review(task, o.spec, o.tests, o.candidate, out), rnd)
                o.review = rv.text.strip()[:2000]
                if cfg.review_must_approve and prompts.verdict_of(o.review) != "APPROVE":
                    ok, o.failures = False, f"tests passed ({passed}) but the verifier did not approve:\n{o.review}"
            elif not ok and cfg.adjudicate and passed + failed > 0 and rnd < cfg.max_rounds:
                # The verifier decides whether the code or the planner's tests break the task statement.
                rv = self._ask(o, "verifier", prompts.adjudicate(task, o.spec, o.tests, o.candidate, out), rnd)
                o.review = rv.text.strip()[:2000]
                if prompts.blame_of(o.review) == "TESTS" and replans > 0:
                    replans -= 1
                    fb = self._plan(o, f"The verifier upheld a dispute against your tests:\n{o.review}\n\nTest output:\n{out}")
                    if fb:
                        o.status, o.error = "escalated", f"replanned tests unusable: {fb}"
                        return
                    o.failures, o.review = "", ""  # new tests: the implementer starts from its last candidate
            if ok:
                o.status = "pass"
                return
        o.status, o.error = "escalated", f"no passing candidate after {cfg.max_rounds} rounds"


def escalation_md(o: Outcome, out_dir: Path) -> Path:
    p = out_dir / f"ESCALATION-{o.task.id}.md"
    p.write_text(
        f"# Escalation: {o.task.id}\n\nStatus: **{o.status}** after {o.rounds} round(s).\n\nReason: {o.error}\n\n"
        f"Action for palmer: read the last failures below, then either fix the task/tests, raise run.max_rounds, "
        f"or swap the implementer model in the config. Nothing was retried past the cap.\n\n"
        f"## Task\n\n{o.task.prompt}\n\n## Planner spec\n\n{o.spec or '(none)'}\n\n"
        f"## Planner tests ({prompts.SPEC_TESTS})\n\n```python\n{o.tests}```\n\n## Last candidate ({o.task.target})\n\n"
        f"```python\n{o.candidate}```\n\n## Exact failures\n\n```\n{o.failures[-4000:]}\n```\n\n"
        f"## Verifier review\n\n{o.review or '(none)'}\n\n"
        f"## Receipts\n\n" + "\n".join(f"- {s['role']} r{s['round']}: aimeter record `{s['record']}`" for s in o.steps) + "\n")
    return p
