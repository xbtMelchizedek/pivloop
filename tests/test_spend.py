import json
from decimal import Decimal

import pytest

from pivloop import spend
from pivloop.config import Route, Spend
from pivloop.errors import SpendCapError

PAID = Route("or", "openai", True, base_url="https://openrouter.ai/api/v1", key_env="OPENROUTER_API_KEY")
FREE = Route("loc", "openai", False, base_url="http://127.0.0.1:1/v1")
MODEL = "google/gemini-4-neon"  # $3 in / $15 out per 1M in the pinned table


def g(tmp_path, run=None, day=None, clock=lambda: 1_796_100_000):
    return spend.Guard(Spend(None if run is None else Decimal(run), None if day is None else Decimal(day), tmp_path / "l.jsonl"), "r1", clock)


def test_pinned_prices_cover_default_models():
    for m in ("google/gemini-4-neon", "anthropic/claude-opus-5.5", "anthropic/claude-fable-5.2", "openai/gpt-6-astra"):
        assert spend.price_row(m) is not None, m


def test_worst_case_math():
    assert spend.worst_case_usd(MODEL, 1_000_000, 1_000_000) == Decimal(18)
    assert spend.worst_case_usd("not/a-model", 1, 1) is None


@pytest.mark.parametrize("run,day", [(None, None), ("1", None), (None, "1")])
def test_s1_paid_refused_without_both_caps(tmp_path, run, day):
    with pytest.raises(SpendCapError):
        g(tmp_path, run, day).before(PAID, MODEL, 100, 100)


def test_free_route_never_blocked(tmp_path):
    assert g(tmp_path).before(FREE, "anything", 10**9, 10**6) == 0


def test_s2_run_cap_is_pre_call(tmp_path):
    gd = g(tmp_path, "0.01", "10")
    with pytest.raises(SpendCapError) as e:
        gd.before(PAID, MODEL, 1000, 500)  # 0.003 + 0.0075 = 0.0105 > 0.01
    assert e.value.cap == "max_usd_per_run"


def test_s2_equality_edge_allowed(tmp_path):
    gd = g(tmp_path, "0.0105", "10")
    assert gd.before(PAID, MODEL, 1000, 500) == Decimal("0.0105")


def test_s2_run_cap_accumulates(tmp_path):
    gd = g(tmp_path, "0.02", "10")
    wc = gd.before(PAID, MODEL, 1000, 500)
    gd.after(PAID, MODEL, wc, None, "rec1")  # unknown charge books worst case
    with pytest.raises(SpendCapError):
        gd.before(PAID, MODEL, 1000, 500)


def test_s2_day_cap_reads_ledger_across_runs(tmp_path):
    g1 = g(tmp_path, "1", "0.015")
    g1.after(PAID, MODEL, Decimal("0.01"), "0.01", "rec1")
    g2 = g(tmp_path, "1", "0.015")  # new run, same day
    with pytest.raises(SpendCapError) as e:
        g2.before(PAID, MODEL, 1000, 500)
    assert e.value.cap == "max_usd_per_day"


def test_day_rolls_over_in_et(tmp_path):
    g1 = g(tmp_path, "1", "0.015", clock=lambda: 1_796_100_000)
    g1.after(PAID, MODEL, Decimal("0.01"), "0.01", "rec1")
    g2 = g(tmp_path, "1", "0.015", clock=lambda: 1_796_100_000 + 86_400)
    assert g2.before(PAID, MODEL, 1000, 500) > 0


def test_s3_unpriced_paid_model_refused(tmp_path):
    with pytest.raises(SpendCapError, match="price"):
        g(tmp_path, "100", "100").before(PAID, "vendor/unknown-model", 10, 10)


def test_s4_reported_usd_booked_and_ledger_mode_600(tmp_path):
    gd = g(tmp_path, "1", "1")
    gd.after(PAID, MODEL, Decimal("0.5"), "0.0012", "rec1")
    row = json.loads((tmp_path / "l.jsonl").read_text())
    assert row["usd"] == "0.0012" and row["basis"] == "provider-reported"
    assert (tmp_path / "l.jsonl").stat().st_mode & 0o777 == 0o600


def test_corrupt_ledger_fails_closed(tmp_path):
    (tmp_path / "l.jsonl").write_text("{not json\n")
    with pytest.raises(SpendCapError):
        g(tmp_path, "1", "1").before(PAID, MODEL, 10, 10)
