#!/usr/bin/env python3
"""Diagnostic, not a pass metric: does each run's LAST candidate pass the task's hidden tests on their own?

A yes next to a loop fail means the planner's tests (not the code) were wrong. The loop never sees hidden tests;
this runs after the fact, in the same bubblewrap sandbox as the verifier.
usage: python scripts/hidden_only.py results/<run>/results.jsonl --tasks-dir tasks
"""
import argparse
import json
from pathlib import Path

from proofroute import verifier as prv

from pivloop import tasks

ap = argparse.ArgumentParser()
ap.add_argument("results")
ap.add_argument("--tasks-dir", default="tasks")
a = ap.parse_args()
by_id = {t.id: t for t in tasks.load_many([], a.tasks_dir)}
out = []
for line in Path(a.results).read_text().splitlines():
    r = json.loads(line)
    t = by_id[r["task"]]
    if not r["candidate"].strip() or prv.screen(r["candidate"]):
        out.append({"task": t.id, "loop_pass": r["pass"], "hidden_only_pass": False, "why": "no runnable candidate"})
        continue
    run = prv.run_suite({t.target: r["candidate"]}, t.hidden, 30)
    out.append({"task": t.id, "loop_pass": r["pass"], "hidden_only_pass": run.exit_code == 0 and run.failed == 0 and run.passed > 0,
                "hidden_passed": run.passed, "hidden_failed": run.failed})
for o in out:
    print(json.dumps(o))
