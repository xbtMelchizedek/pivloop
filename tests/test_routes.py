from decimal import Decimal

import pytest
from aimeter import keys as akeys
from aimeter import record as arecord
from aimeter.meter import Meter, Store

from conftest import SENTINEL
from pivloop.config import Role, Route, Spend
from pivloop.errors import RouteError, SpendCapError
from pivloop.routes import Caller
from pivloop.spend import Guard

ROLE = Role("planner", "r", "google/gemini-4-neon", 100, 0.0)


def mk(tmp_path, url, paid=True, run="1", day="1"):
    route = Route("r", "openai", paid, base_url=url, key_env="OPENROUTER_API_KEY" if paid else "", provider="openrouter")
    meter = Meter(akeys.load_or_create("meter", tmp_path / "k"), Store(tmp_path / "rec.jsonl"))
    guard = Guard(Spend(Decimal(run) if run else None, Decimal(day) if day else None, tmp_path / "ledger.jsonl"), "run")
    return route, Caller(meter, guard, env={"OPENROUTER_API_KEY": SENTINEL}), guard


def all_text(tmp_path):
    return "".join(p.read_text(errors="replace") for p in tmp_path.rglob("*") if p.is_file() and p.suffix != ".seed")


def test_paid_call_signed_record_reported_usd_key_only_in_header(tmp_path, fake):
    f = fake([(200, "hello", {"prompt_tokens": 12, "completion_tokens": 3, "cost": 0.000081})])
    route, caller, guard = mk(tmp_path, f.url)
    r = caller.call(route, ROLE, "hi", {"task": "t"})
    assert r.text == "hello" and r.usd_charged == "0.000081"
    assert arecord.verify(r.record) and r.record["cost"]["basis"] == "provider-reported"
    assert r.record["meta"]["role"] == "planner" and r.record["tokens"] == {"in": 12, "out": 3, "source": "provider-reported"}
    assert f.requests[0]["auth"] == f"Bearer {SENTINEL}" and f.requests[0]["path"] == "/v1/chat/completions"
    assert SENTINEL not in all_text(tmp_path)
    assert guard.run_spent == Decimal("0.000081")


def test_cap_stops_before_any_byte_is_sent(tmp_path, fake):
    f = fake([(200, "x", None)])
    route, caller, _ = mk(tmp_path, f.url, run="0.000001")
    with pytest.raises(SpendCapError):
        caller.call(route, ROLE, "hi", {})
    assert f.requests == []


def test_no_caps_no_paid_call(tmp_path, fake):
    f = fake([(200, "x", None)])
    route, caller, _ = mk(tmp_path, f.url, run=None, day=None)
    with pytest.raises(SpendCapError):
        caller.call(route, ROLE, "hi", {})
    assert f.requests == []


def test_http_error_is_booked_redacted_and_metered(tmp_path, fake):
    f = fake([(401, f"bad key {SENTINEL}", None)])
    route, caller, guard = mk(tmp_path, f.url)
    with pytest.raises(RouteError) as e:
        caller.call(route, ROLE, "hi", {})
    assert SENTINEL not in str(e.value) and "[redacted]" in str(e.value)
    assert guard.run_spent > 0  # unknown charge on a failed paid call books the worst case
    assert len((tmp_path / "rec.jsonl").read_text().splitlines()) == 1


def test_missing_key_env_is_a_route_error(tmp_path, fake):
    f = fake([])
    route, caller, _ = mk(tmp_path, f.url)
    caller.env = {}
    with pytest.raises(RouteError, match="OPENROUTER_API_KEY is not set"):
        caller.call(route, ROLE, "hi", {})
    assert f.requests == []


def test_local_route_has_no_usd_and_no_auth_header(tmp_path, fake):
    f = fake([(200, "ok", {"prompt_tokens": 5, "completion_tokens": 1})])
    route, caller, guard = mk(tmp_path, f.url, paid=False)
    r = caller.call(route, ROLE, "hi", {})
    assert r.usd_charged is None and r.record["cost"]["basis"] == "self-hosted"
    assert f.requests[0]["auth"] is None and guard.run_spent == 0


def test_cli_adapter_stub(tmp_path):
    route = Route("c", "cli", False, command=("cat",), provider="cli:cat", timeout_s=10)
    meter = Meter(akeys.load_or_create("meter", tmp_path / "k"), Store(tmp_path / "rec.jsonl"))
    caller = Caller(meter, Guard(Spend(None, None, tmp_path / "l"), "r"), env={"PATH": "/usr/bin:/bin", "OPENROUTER_API_KEY": SENTINEL})
    r = caller.call(route, ROLE, "echo me", {})
    assert r.text == "echo me" and arecord.verify(r.record) and r.record["meta"]["adapter"] == "cli"
