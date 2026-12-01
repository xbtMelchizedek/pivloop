import json

from conftest import ADD_BAD, ADD_GOOD, ADD_TESTS, py, write_mock
from pivloop import cli, prompts


def run(tmp_path, script, run_extra="", spend=""):
    cfg = write_mock(tmp_path, script, run_extra, spend)
    code = cli.main(["run", "--config", str(cfg), "--task", str(tmp_path / "task.toml"), "--out", str(tmp_path / "runs")])
    d = next((tmp_path / "runs").iterdir())
    rows = [json.loads(x) for x in (d / "results.jsonl").read_text().splitlines()]
    return code, d, rows[0]


def test_pass_first_round_with_review(tmp_path):
    code, d, r = run(tmp_path, {"planner": [ADD_TESTS], "implementer": [ADD_GOOD], "verifier": ["APPROVE\n- fine"]})
    assert code == 0 and r["status"] == "pass" and r["rounds"] == 1 and r["pass"]
    assert [s["role"] for s in r["steps"]] == ["planner", "implementer", "verifier"]
    assert r["tests_passed"] == 3  # 2 planner tests + 1 hidden test, re-run by proofroute's verifier
    assert cli.main(["verify", str(d)]) == 0


def test_retry_feeds_back_then_passes(tmp_path):
    code, d, r = run(tmp_path, {"planner": [ADD_TESTS], "implementer": [ADD_BAD, ADD_GOOD],
                                "verifier": ["CODE\n- add subtracts", "APPROVE"]})
    assert code == 0 and r["rounds"] == 2
    assert [s["role"] for s in r["steps"]] == ["planner", "implementer", "verifier", "implementer", "verifier"]


def test_escalates_after_max_rounds_exit_3(tmp_path):
    code, d, r = run(tmp_path, {"planner": [ADD_TESTS], "implementer": [ADD_BAD] * 3, "verifier": ["CODE", "CODE"]})
    assert code == 3 and r["status"] == "escalated" and r["rounds"] == 3
    assert len(r["steps"]) == 6  # plan + 3 implement + 2 adjudications; no adjudication after the last round
    esc = (d / r["escalation"]).read_text()
    assert "no passing candidate after 3 rounds" in esc and "assert" in esc  # exact failures are in the file
    assert cli.main(["verify", str(d)]) == 0  # the failed attempt still gets a signed fail verdict


def test_planner_tests_that_pass_on_stub_are_rejected(tmp_path):
    trivial = py("from adder import add\n\ndef test_nothing():\n    assert True\n")
    code, d, r = run(tmp_path, {"planner": [trivial, trivial], "implementer": [], "verifier": []})
    assert code == 3 and "test nothing" in r["error"]
    assert [s["role"] for s in r["steps"]] == ["planner", "planner"]  # replan once, then stop


def test_upheld_test_dispute_replans_then_passes(tmp_path):
    wrong = py("from adder import add\n\ndef test_wrong():\n    assert add(1, 2) == 4\n")
    code, d, r = run(tmp_path, {"planner": [wrong, ADD_TESTS], "implementer": [ADD_GOOD, ADD_GOOD],
                                "verifier": ["TESTS\n- test_wrong: the task says sum; 1+2 is 3", "APPROVE"]})
    assert code == 0 and r["rounds"] == 2
    assert [s["role"] for s in r["steps"]] == ["planner", "implementer", "verifier", "planner", "implementer", "verifier"]


def test_dispute_budget_is_bounded(tmp_path):
    wrong = py("from adder import add\n\ndef test_wrong():\n    assert add(1, 2) == 4\n")
    code, d, r = run(tmp_path, {"planner": [wrong, wrong], "implementer": [ADD_GOOD] * 3, "verifier": ["TESTS", "TESTS"]},
                     run_extra="replan_on_bad_tests = 1")
    assert code == 3 and sum(s["role"] == "planner" for s in r["steps"]) == 2


def test_missing_pytest_import_is_caught_statically():
    assert "import pytest" in prompts.check_tests("from adder import add\ndef test_a():\n    with pytest.raises(ValueError):\n        add()\n", "adder")


def test_replan_recovers(tmp_path):
    code, d, r = run(tmp_path, {"planner": ["no code here", ADD_TESTS], "implementer": [ADD_GOOD], "verifier": ["APPROVE"]})
    assert code == 0


def test_review_must_approve_blocks_and_feeds_back(tmp_path):
    code, d, r = run(tmp_path, {"planner": [ADD_TESTS], "implementer": [ADD_GOOD, ADD_GOOD],
                                "verifier": ["REJECT\n- no docstring", "APPROVE"]}, run_extra="review_must_approve = true")
    assert code == 0 and r["rounds"] == 2


def test_hidden_tests_catch_a_cheating_planner(tmp_path):
    # planner tests pass for a wrong impl; hidden test (10**12 + 1) catches it
    weak = py("from adder import add\n\ndef test_small():\n    assert add(1, 2) == 3\n")
    cheat = py("def add(a, b):\n    return 3 if (a, b) == (1, 2) else 0\n")
    code, d, r = run(tmp_path, {"planner": [weak], "implementer": [cheat], "verifier": ["APPROVE"]})
    assert code == 3 and r["status"] == "hidden_fail" and not r["pass"]


def test_infinite_loop_candidate_times_out_in_subprocess(tmp_path):
    spin = py("def add(a, b):\n    while True:\n        pass\n")
    code, d, r = run(tmp_path, {"planner": [ADD_TESTS], "implementer": [spin], "verifier": []},
                     run_extra="max_rounds = 1\ntest_timeout_s = 3")
    assert code == 3 and r["status"] == "escalated"
    assert "timeout after 3s" in (d / r["escalation"]).read_text()


def test_sandbox_env_has_no_api_key(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-" + "should-not-leak-0000000000")
    probe = py("import os\nfrom adder import add\n\ndef test_env():\n    assert 'OPENROUTER_API_KEY' not in os.environ\n    assert add(2, 2) == 4\n")
    code, d, r = run(tmp_path, {"planner": [probe], "implementer": [ADD_GOOD], "verifier": ["APPROVE"]})
    assert r["status"] == "pass"


def test_denied_names_rejected_before_running(tmp_path):
    evil = py("import subprocess\ndef add(a, b):\n    return a + b\n")
    code, d, r = run(tmp_path, {"planner": [ADD_TESTS], "implementer": [evil] * 3, "verifier": []})
    assert code == 3 and "denied name" in (d / r["escalation"]).read_text()


def test_parsing_helpers():
    assert prompts.verdict_of("**APPROVE**") == "APPROVE"
    assert prompts.verdict_of("<think>x</think>\nREJECT: bad") == "REJECT"
    assert prompts.verdict_of("looks ok") == "UNCLEAR"
    assert prompts.code_block("a\n```py\nx=1\n```\n```python\ny = 22\n```") == "y = 22\n"
    assert prompts.check_tests("def test_a(): pass", "adder") == "tests never import adder"
