"""Task files (TOML): what to build, the target module, and optional hidden tests the loop never sees.

Hidden tests are the honesty check on the planner: a loop that passes its own tests but fails the hidden
ones is reported as a fail, not a pass.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .errors import ConfigError

PATH_RE = re.compile(r"^[a-z0-9_]{1,40}\.py$")  # same rule as proofroute schema.PATH_RE (flat files only)
ID_RE = re.compile(r"^[a-z0-9_-]{1,40}$")


@dataclass(frozen=True)
class Task:
    id: str
    target: str
    prompt: str
    hidden: dict[str, str] = field(default_factory=dict)

    @property
    def module(self) -> str:
        return self.target[:-3]


def load(path: str | Path) -> Task:
    p = Path(path)
    try:
        d = tomllib.loads(p.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(str(p), str(e)) from None
    if set(d) - {"id", "target", "prompt", "hidden"}:
        raise ConfigError(str(p), f"unknown keys {sorted(set(d) - {'id', 'target', 'prompt', 'hidden'})}")
    if not isinstance(d.get("id"), str) or not ID_RE.fullmatch(d["id"]):
        raise ConfigError(f"{p}:id", "expected [a-z0-9_-]{1,40}")
    if not isinstance(d.get("target"), str) or not PATH_RE.fullmatch(d["target"]) or d["target"].startswith("test"):
        raise ConfigError(f"{p}:target", "expected a flat module file like rle.py (not test_*)")
    if not isinstance(d.get("prompt"), str) or not 1 <= len(d["prompt"]) <= 4000:
        raise ConfigError(f"{p}:prompt", "1..4000 chars")
    hidden = d.get("hidden") or {}
    for k, v in hidden.items():
        if not PATH_RE.fullmatch(k) or not k.startswith("test_hidden_") or not isinstance(v, str):
            raise ConfigError(f"{p}:hidden.{k}", "hidden test files are named test_hidden_*.py")
    return Task(d["id"], d["target"], d["prompt"], dict(hidden))


def load_many(paths: list[str], tasks_dir: str | None) -> list[Task]:
    files = [Path(x) for x in paths]
    if tasks_dir:
        files += sorted(Path(tasks_dir).glob("*.toml"))
    out = [load(f) for f in files]
    ids = [t.id for t in out]
    if len(set(ids)) != len(ids):
        raise ConfigError("tasks", "duplicate task ids")
    if not out:
        raise ConfigError("tasks", "no tasks given")
    return out
