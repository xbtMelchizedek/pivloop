"""pivloop CLI: run | report | verify | check-config.

Exit codes: 0 every task passed, 2 config error, 3 escalated (see ESCALATION-*.md), 4 spend cap stop,
5 route error (model unreachable). Worst code wins when tasks differ.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from datetime import datetime
from pathlib import Path

from aimeter import keys as akeys
from aimeter import record as arecord
from aimeter.meter import Meter, Store

from . import __version__, bundle, config, loop, report, tasks
from .errors import EXIT_CONFIG, EXIT_ESCALATED, EXIT_FAIL, EXIT_OK, EXIT_ROUTE, EXIT_SPEND, ConfigError
from .routes import Caller
from .spend import Guard

KEYDIR = Path(os.environ.get("PIVLOOP_KEYS", Path.home() / ".pivloop" / "keys"))
STATUS_EXIT = {"pass": EXIT_OK, "escalated": EXIT_ESCALATED, "hidden_fail": EXIT_ESCALATED, "spend_cap": EXIT_SPEND,
               "route_error": EXIT_ROUTE}
SEVERITY = [EXIT_OK, EXIT_ESCALATED, EXIT_ROUTE, EXIT_SPEND]


def _write_jsonl(p: Path, rows: list[dict]) -> None:
    with open(p, "a") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n")


def cmd_run(a) -> int:
    cfg = config.load(a.config)
    ts = tasks.load_many(a.task or [], a.tasks_dir)
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    out = Path(a.out) / run_id
    out.mkdir(parents=True, exist_ok=False)
    meter = Meter(akeys.load_or_create("meter", KEYDIR), Store(out / "records.jsonl"))
    guard = Guard(cfg.spend, run_id)
    lp = loop.Loop(cfg, Caller(meter, guard), run_id)
    poster, ver = akeys.load_or_create("poster", KEYDIR), akeys.load_or_create("verifier", KEYDIR)
    impl_route = cfg.route_for("implementer")
    provider = akeys.load_or_create(f"provider-{bundle.venue_for(impl_route)}", KEYDIR)
    roles = {n: {"route": r.route, "model": r.model, "paid": cfg.routes[r.route].paid} for n, r in cfg.roles.items()}
    worst = EXIT_OK
    rows = []
    for t in ts:
        o = lp.run(t)
        b = bundle.row(o, impl_route, poster, provider, ver, cfg.test_timeout_s, cfg.allow_unsandboxed)
        vpass = bool(b and b["verdict"]["pass"])
        status = "hidden_fail" if o.status == "pass" and not vpass else o.status
        if status == "hidden_fail":
            o.error = f"loop tests passed but the independent proofroute verdict failed: {b['verdict']['reason'] if b else 'no bundle'}"
        o.status = status
        esc = None if status == "pass" else str(loop.escalation_md(o, out).name)
        row = {"v": "pivloop.result/0", "run": run_id, "task": t.id, "status": status, "pass": status == "pass",
               "rounds": o.rounds, "roles": roles, "error": o.error or None, "escalation": esc,
               "verdict_reason": b["verdict"]["reason"] if b else None,
               "tests_passed": b["verdict"]["tests_passed"] if b else None, "tests_failed": b["verdict"]["tests_failed"] if b else None,
               "wall_ms": o.wall_ms, "steps": o.steps, "records": o.records,
               "proofroute": {k: b[k]["id"] for k in ("job", "bid", "receipt", "verdict")} if b else None,
               "candidate": o.candidate, "tests": o.tests}
        rows.append(row)
        _write_jsonl(out / "results.jsonl", [row])
        if b:
            _write_jsonl(out / "bundle.jsonl", [{k: v for k, v in b.items() if k != "hidden"}])
        code = STATUS_EXIT[status]
        worst = max(worst, code, key=SEVERITY.index)
        print(json.dumps({"task": t.id, "status": status, "rounds": o.rounds, "verdict": row["verdict_reason"],
                          "calls": len(o.steps), "s": round(o.wall_ms / 1000, 1)}), flush=True)
        if status == "spend_cap":
            break  # a cap stop ends the run; later tasks would hit the same cap
    summ = report.summarize(rows) | {"run": run_id, "roles": roles, "pivloop": __version__,
                                     "finished": datetime.now().astimezone().isoformat(timespec="seconds")}
    (out / "summary.json").write_text(json.dumps(summ, indent=1) + "\n")
    print(json.dumps(summ))
    print(f"out: {out}", file=sys.stderr)
    return worst


def _rows(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def cmd_report(a) -> int:
    rows = [r for p in a.results for r in _rows(Path(p))]
    print(report.table(rows))
    print()
    print(json.dumps(report.summarize(rows), indent=1))
    return EXIT_OK


def cmd_verify(a) -> int:
    """Every aimeter record verifies, every step points at a record in its row, every bundle row validates and links."""
    from proofroute import schema
    bad = n_rec = n_rows = 0
    for d in a.dirs:
        d = Path(d)
        rows = _rows(d / "results.jsonl")
        ids_by_task = {}
        for r in rows:
            n_rows += 1
            ids = set()
            for rec in r["records"]:
                n_rec += 1
                if not arecord.verify(rec):
                    bad += 1
                    print(f"{d.name}/{r['task']}: bad aimeter record {rec.get('id')}", file=sys.stderr)
                ids.add(rec.get("id"))
            if {s["record"] for s in r["steps"]} != ids:
                bad += 1
                print(f"{d.name}/{r['task']}: steps and records disagree", file=sys.stderr)
            ids_by_task[r["task"]] = (ids, r)
        bpath = d / "bundle.jsonl"
        for b in (_rows(bpath) if bpath.exists() else []):
            try:
                for k in ("job", "bid", "receipt", "verdict"):
                    schema.validate(k, b[k])
                ids, r = ids_by_task[b["task_id"]]
                assert b["verdict"]["receipt"] == b["receipt"]["id"] and b["receipt"]["job"] == b["job"]["id"]
                assert b["receipt"]["meter"]["id"] in ids, "receipt meter record is not one of the run's records"
                assert b["verdict"]["pass"] == r["pass"], "result pass flag disagrees with the signed verdict"
            except (schema.SchemaError, AssertionError, KeyError) as e:
                bad += 1
                print(f"{d.name}/{b.get('task_id')}: bundle row invalid: {e}", file=sys.stderr)
    print(json.dumps({"rows": n_rows, "records": n_rec, "invalid": bad}))
    return EXIT_FAIL if bad else EXIT_OK


def cmd_check(a) -> int:
    cfg = config.load(a.config)
    for n, r in cfg.roles.items():
        rt = cfg.routes[r.route]
        key = f" key_env={rt.key_env} set={bool(os.environ.get(rt.key_env))}" if rt.key_env else ""
        print(f"{n:12s} {rt.kind:6s} {r.route:14s} {r.model}  paid={rt.paid}{key}")
    s = cfg.spend
    print(f"caps: run={s.max_usd_per_run} day={s.max_usd_per_day} ledger={s.ledger}")
    if any(cfg.routes[r.route].paid for r in cfg.roles.values()) and (s.max_usd_per_run is None or s.max_usd_per_day is None):
        print("paid routes will be REFUSED: set MAX_USD_PER_RUN and MAX_USD_PER_DAY (or [spend] in the config)")
    return EXIT_OK


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pivloop", description="plan -> implement -> verify with three swappable models")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--config", required=True)
    r.add_argument("--task", action="append", help="task TOML (repeatable)")
    r.add_argument("--tasks-dir")
    r.add_argument("--out", default="runs")
    rp = sub.add_parser("report")
    rp.add_argument("results", nargs="+")
    v = sub.add_parser("verify")
    v.add_argument("dirs", nargs="+", help="run directories")
    c = sub.add_parser("check-config")
    c.add_argument("config")
    a = ap.parse_args(argv)
    try:
        return {"run": cmd_run, "report": cmd_report, "verify": cmd_verify, "check-config": cmd_check}[a.cmd](a)
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_CONFIG


if __name__ == "__main__":
    sys.exit(main())
