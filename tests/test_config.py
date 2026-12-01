import pytest

from pivloop import config
from pivloop.errors import ConfigError

BASE = {
    "routes": {"or": {"kind": "openai", "paid": True, "base_url": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY"},
               "loc": {"kind": "openai", "paid": False, "base_url": "http://127.0.0.1:8093/v1"}},
    "roles": {"planner": {"route": "or", "model": "google/gemini-4-neon"},
              "implementer": {"route": "or", "model": "anthropic/claude-opus-5.5"},
              "verifier": {"route": "loc", "model": "qwen"}},
}


def mod(**kw):
    import copy
    d = copy.deepcopy(BASE)
    for path, v in kw.items():
        cur = d
        *head, last = path.split("__")
        for h in head:
            cur = cur.setdefault(h, {})
        if v is None:
            cur.pop(last, None)
        else:
            cur[last] = v
    return d


def test_valid_and_swappable_per_role():
    c = config.parse(BASE, env={})
    assert c.roles["implementer"].model == "anthropic/claude-opus-5.5"
    assert c.route_for("verifier").name == "loc"
    assert c.max_rounds == 3 and c.review == "on_pass"


@pytest.mark.parametrize("path,val,where", [
    ("routes__or__paid", None, "paid"),                       # paid must be declared
    ("routes__or__key_env", None, "key_env"),                 # paid needs a key env
    ("routes__or__key_env", "sk-or-v1-abc", "key_env"),       # a key pasted where a NAME goes
    ("routes__or__base_url", "http://evil.example/v1", "base_url"),  # key never over plain http off-box
    ("routes__or__surprise", 1, "unknown"),
    ("roles__verifier", None, "roles"),
    ("roles__planner__route", "nope", "route"),
    ("run__max_rounds", 0, "max_rounds"),
    ("run__max_rounds", 11, "max_rounds"),
    ("run__review", "sometimes", "review"),
    ("spend__max_usd_per_run", -1, "max_usd_per_run"),
    ("spend__max_usd_per_run", "NaN", "max_usd_per_run"),
])
def test_rejects(path, val, where):
    with pytest.raises(ConfigError) as e:
        config.parse(mod(**{path: val}), env={})
    assert where in str(e.value)


def test_cli_route_cannot_be_paid():
    d = mod(routes__c={"kind": "cli", "paid": True, "command": ["claude", "-p"]})
    with pytest.raises(ConfigError, match="cli routes"):
        config.parse(d, env={})


def test_env_caps_override_file():
    c = config.parse(mod(spend={"max_usd_per_run": 5, "max_usd_per_day": 50}), env={"MAX_USD_PER_RUN": "0.25"})
    assert str(c.spend.max_usd_per_run) == "0.25" and str(c.spend.max_usd_per_day) == "50"


def test_shipped_configs_parse():
    from pathlib import Path
    for p in sorted(Path(__file__).resolve().parents[1].glob("configs/*.toml")):
        c = config.load(p, env={})
        assert set(c.roles) == {"planner", "implementer", "verifier"}, p
