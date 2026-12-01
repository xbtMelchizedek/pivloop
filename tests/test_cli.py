import json
import subprocess
import sys
from pathlib import Path

from conftest import ADD_GOOD, ADD_TESTS, SENTINEL, openai_cfg
from pivloop import cli

ROOT = Path(__file__).resolve().parents[1]


def _run(tmp_path, cfg):
    return cli.main(["run", "--config", str(cfg), "--task", str(tmp_path / "task.toml"), "--out", str(tmp_path / "runs")])


def test_paid_route_without_caps_exits_4_and_sends_nothing(tmp_path, fake, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", SENTINEL)
    f = fake([(200, ADD_TESTS, None)])
    assert _run(tmp_path, openai_cfg(tmp_path, f.url, paid=True)) == 4
    assert f.requests == []
    d = next((tmp_path / "runs").iterdir())
    assert "spend cap" in (d / "ESCALATION-adder.md").read_text()


def test_paid_run_under_cap_reports_usd_per_pass_and_never_writes_key(tmp_path, fake, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", SENTINEL)
    monkeypatch.setenv("MAX_USD_PER_RUN", "0.5")
    monkeypatch.setenv("MAX_USD_PER_DAY", "1")
    monkeypatch.setenv("PIVLOOP_SPEND_LEDGER", str(tmp_path / "ledger.jsonl"))
    u = {"prompt_tokens": 100, "completion_tokens": 50, "cost": 0.001}
    f = fake([(200, ADD_TESTS, u), (200, ADD_GOOD, u), (200, "APPROVE", u)])
    assert _run(tmp_path, openai_cfg(tmp_path, f.url, paid=True)) == 0
    d = next((tmp_path / "runs").iterdir())
    s = json.loads((d / "summary.json").read_text())
    assert s["usd_total"] == "0.003" and s["usd_per_pass"] == "0.003" and s["passes"] == 1
    assert all(r["auth"] == f"Bearer {SENTINEL}" for r in f.requests)
    assert all("usage" not in r["body"] for r in f.requests)  # extra_body is sent only when configured
    for p in list(tmp_path.rglob("*")):
        if p.is_file() and p.suffix != ".seed":
            assert SENTINEL not in p.read_text(errors="replace"), p


def test_run_cap_hits_mid_task_exit_4(tmp_path, fake, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", SENTINEL)
    # worst case for one 500-token call on gemini-4-neon is ~ $0.0075 + input bytes; cap fits only one call
    monkeypatch.setenv("MAX_USD_PER_RUN", "0.012")
    monkeypatch.setenv("MAX_USD_PER_DAY", "1")
    monkeypatch.setenv("PIVLOOP_SPEND_LEDGER", str(tmp_path / "ledger.jsonl"))
    f = fake([(200, ADD_TESTS, {"prompt_tokens": 1, "completion_tokens": 1})])  # no cost reported -> worst case booked
    assert _run(tmp_path, openai_cfg(tmp_path, f.url, paid=True)) == 4
    assert len(f.requests) == 1


def test_local_route_end_to_end_usd_na(tmp_path, fake):
    u = {"prompt_tokens": 10, "completion_tokens": 5}
    f = fake([(200, ADD_TESTS, u), (200, ADD_GOOD, u), (200, "APPROVE", u)])
    assert _run(tmp_path, openai_cfg(tmp_path, f.url, paid=False, model="qwen-local")) == 0
    d = next((tmp_path / "runs").iterdir())
    s = json.loads((d / "summary.json").read_text())
    assert s["usd_per_pass"] == "n/a (local)" and s["tokens_in_total"] == 30 and s["model_calls"] == 3


def test_bundle_is_proofroute_verify_runs_compatible(tmp_path, fake):
    u = {"prompt_tokens": 10, "completion_tokens": 5}
    f = fake([(200, ADD_TESTS, u), (200, ADD_GOOD, u), (200, "APPROVE", u)])
    _run(tmp_path, openai_cfg(tmp_path, f.url, paid=False, model="qwen-local"))
    d = next((tmp_path / "runs").iterdir())
    p = subprocess.run([sys.executable, "-m", "proofroute.cli", "verify-runs", str(d / "bundle.jsonl")], capture_output=True, text=True)
    assert p.returncode == 0 and json.loads(p.stdout) == {"rows": 1, "invalid": 0}


def test_verify_detects_tampering(tmp_path, fake):
    u = {"prompt_tokens": 10, "completion_tokens": 5}
    f = fake([(200, ADD_TESTS, u), (200, ADD_GOOD, u), (200, "APPROVE", u)])
    _run(tmp_path, openai_cfg(tmp_path, f.url, paid=False, model="qwen-local"))
    d = next((tmp_path / "runs").iterdir())
    row = json.loads((d / "results.jsonl").read_text())
    row["records"][1]["tokens"]["out"] = 1  # rewrite a measured number
    (d / "results.jsonl").write_text(json.dumps(row) + "\n")
    assert cli.main(["verify", str(d)]) == 1


def test_bad_config_exits_2(tmp_path):
    (tmp_path / "bad.toml").write_text("[roles.planner]\nroute='x'\n")
    assert cli.main(["check-config", str(tmp_path / "bad.toml")]) == 2


def test_committed_results_verify():
    runs = sorted((ROOT / "results").glob("*/results.jsonl"))
    for r in runs:
        assert cli.main(["verify", str(r.parent)]) == 0, r
