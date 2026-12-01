"""TOML config: routes (how to reach a model) and roles (which model plays planner / implementer / verifier).

Validated up front so a bad config fails before any network call (dev-taste T1).
Secrets are never in the file: an openai-kind route names the env var that holds its key.
"""
from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from .errors import ConfigError

ROLES = ("planner", "implementer", "verifier")
ROUTE_KINDS = {"openai", "mock", "cli"}
REVIEW = {"always", "on_pass", "never"}
ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


@dataclass(frozen=True)
class Route:
    name: str
    kind: str
    paid: bool
    base_url: str = ""
    key_env: str = ""
    pid_file: str = ""
    provider: str = ""
    script: str = ""
    command: tuple[str, ...] = ()
    timeout_s: int = 600
    extra_body: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Role:
    name: str
    route: str
    model: str
    max_tokens: int
    temperature: float


@dataclass(frozen=True)
class Spend:
    max_usd_per_run: Decimal | None
    max_usd_per_day: Decimal | None
    ledger: Path


@dataclass(frozen=True)
class Config:
    routes: dict[str, Route]
    roles: dict[str, Role]
    spend: Spend
    max_rounds: int
    test_timeout_s: int
    review: str
    review_must_approve: bool
    replan_on_bad_tests: int
    allow_unsandboxed: bool = False
    adjudicate: bool = True

    def route_for(self, role: str) -> Route:
        return self.routes[self.roles[role].route]


def _usd(v, where: str) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        raise ConfigError(where, f"not a number: {v!r}") from None
    if not d.is_finite() or d <= 0:
        raise ConfigError(where, "cap must be a positive number")
    return d


def _int(v, where: str, lo: int, hi: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ConfigError(where, f"expected int in [{lo},{hi}]")
    return v


def _route(name: str, r: dict) -> Route:
    w = f"routes.{name}"
    known = {"kind", "paid", "base_url", "key_env", "pid_file", "provider", "script", "command", "timeout_s", "extra_body"}
    if set(r) - known:
        raise ConfigError(w, f"unknown keys {sorted(set(r) - known)}")
    kind = r.get("kind")
    if kind not in ROUTE_KINDS:
        raise ConfigError(f"{w}.kind", f"expected one of {sorted(ROUTE_KINDS)}")
    if not isinstance(r.get("paid"), bool):
        raise ConfigError(f"{w}.paid", "must be declared true or false (no default: a route is not assumed free)")
    timeout = _int(r.get("timeout_s", 600), f"{w}.timeout_s", 1, 3600)
    extra = r.get("extra_body", {})
    if not isinstance(extra, dict):
        raise ConfigError(f"{w}.extra_body", "must be a table")
    if kind == "openai":
        u = urlsplit(r.get("base_url", ""))
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ConfigError(f"{w}.base_url", "must be an http(s) URL")
        key_env = r.get("key_env", "")
        if key_env and not ENV_RE.fullmatch(key_env):
            raise ConfigError(f"{w}.key_env", "must be an env var NAME, not a key")
        if key_env and u.scheme != "https" and u.hostname not in LOOPBACK:
            raise ConfigError(f"{w}.base_url", "a key is only sent over https or to loopback")
        if r["paid"] and not key_env:
            raise ConfigError(f"{w}.key_env", "a paid route needs key_env")
        return Route(name, kind, r["paid"], base_url=r["base_url"].rstrip("/"), key_env=key_env,
                     pid_file=r.get("pid_file", ""), provider=r.get("provider") or (u.hostname or "openai-compatible"),
                     timeout_s=timeout, extra_body=extra)
    if kind == "mock":
        if r["paid"]:
            raise ConfigError(f"{w}.paid", "a mock route is never paid")
        return Route(name, kind, False, script=r.get("script", ""), provider="mock", timeout_s=timeout)
    cmd = r.get("command")
    if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) for x in cmd):
        raise ConfigError(f"{w}.command", "a cli route needs command = [argv...]; the prompt goes to stdin")
    if r["paid"]:
        # A native CLI bills its own way (subscription or its own key) and reports no USD we can pre-check.
        raise ConfigError(f"{w}.paid", "cli routes can't be pre-checked against the cap; "
                                       "declare paid=false only if it costs nothing per call")
    return Route(name, kind, False, command=tuple(cmd), provider=r.get("provider") or f"cli:{Path(cmd[0]).name}", timeout_s=timeout)


def _role(name: str, r: dict, routes: dict[str, Route]) -> Role:
    w = f"roles.{name}"
    known = {"route", "model", "max_tokens", "temperature"}
    if set(r) - known:
        raise ConfigError(w, f"unknown keys {sorted(set(r) - known)}")
    if r.get("route") not in routes:
        raise ConfigError(f"{w}.route", f"no route named {r.get('route')!r}")
    model = r.get("model")
    if not isinstance(model, str) or not 1 <= len(model) <= 160:
        raise ConfigError(f"{w}.model", "required string")
    t = r.get("temperature", 0)
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not 0 <= t <= 2:
        raise ConfigError(f"{w}.temperature", "expected 0..2")
    return Role(name, r["route"], model, _int(r.get("max_tokens", 1500), f"{w}.max_tokens", 16, 64000), float(t))


def parse(data: dict, env: dict | None = None, base: Path | None = None) -> Config:
    env = os.environ if env is None else env
    for k in set(data) - {"run", "spend", "routes", "roles"}:
        raise ConfigError(k, "unknown section")
    routes = {n: _route(n, r) for n, r in (data.get("routes") or {}).items()}
    if base:
        routes = {n: (r if not r.script or Path(r.script).is_absolute() else
                      Route(**{**r.__dict__, "script": str((base / r.script).resolve())})) for n, r in routes.items()}
    roles_raw = data.get("roles") or {}
    missing = [x for x in ROLES if x not in roles_raw]
    if missing or set(roles_raw) - set(ROLES):
        raise ConfigError("roles", f"need exactly {list(ROLES)}")
    roles = {n: _role(n, roles_raw[n], routes) for n in ROLES}
    run = data.get("run") or {}
    s = data.get("spend") or {}
    # env overrides the file, so an operator can tighten a cap without editing config
    spend = Spend(_usd(env.get("MAX_USD_PER_RUN", s.get("max_usd_per_run")), "spend.max_usd_per_run / MAX_USD_PER_RUN"),
                  _usd(env.get("MAX_USD_PER_DAY", s.get("max_usd_per_day")), "spend.max_usd_per_day / MAX_USD_PER_DAY"),
                  Path(os.path.expanduser(env.get("PIVLOOP_SPEND_LEDGER", s.get("ledger", "~/.pivloop/spend.jsonl")))))
    review = run.get("review", "on_pass")
    if review not in REVIEW:
        raise ConfigError("run.review", f"expected one of {sorted(REVIEW)}")
    must = run.get("review_must_approve", False)
    if not isinstance(must, bool):
        raise ConfigError("run.review_must_approve", "expected bool")
    unsb = run.get("allow_unsandboxed", False)
    if not isinstance(unsb, bool):
        raise ConfigError("run.allow_unsandboxed", "expected bool")
    adj = run.get("adjudicate", True)
    if not isinstance(adj, bool):
        raise ConfigError("run.adjudicate", "expected bool")
    for k in set(run) - {"max_rounds", "test_timeout_s", "review", "review_must_approve", "replan_on_bad_tests",
                         "allow_unsandboxed", "adjudicate"}:
        raise ConfigError(f"run.{k}", "unknown key")
    return Config(routes, roles, spend, _int(run.get("max_rounds", 3), "run.max_rounds", 1, 10),
                  _int(run.get("test_timeout_s", 30), "run.test_timeout_s", 1, 600), review, must,
                  _int(run.get("replan_on_bad_tests", 1), "run.replan_on_bad_tests", 0, 3), unsb, adj)


def load(path: str | Path, env: dict | None = None) -> Config:
    p = Path(path)
    try:
        data = tomllib.loads(p.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(str(p), str(e)) from None
    return parse(data, env, p.parent)
