"""Routes: one small interface, three implementations (openai-compatible HTTP, mock script, native CLI stub).

Every call goes Guard.before -> send -> aimeter Meter.record (signed) -> Guard.after. There is no other path to a
model, so no call can skip the cap or the receipt (dev-taste G1.3: one choke point).
"""
from __future__ import annotations

import http.client
import json
import os
import resource
import subprocess
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from aimeter.meter import Meter, cpu_ms_of, kind_for

from .config import Role, Route
from .errors import RouteError
from .spend import Guard


@dataclass
class Reply:
    text: str
    record: dict
    usd_charged: str | None  # what the guard booked (paid routes); None for free routes


def _redact(s: str, secret: str | None) -> str:
    return s.replace(secret, "[redacted]") if secret else s


def _pid(route: Route) -> int | None:
    try:
        return int(Path(route.pid_file).expanduser().read_text().strip()) if route.pid_file else None
    except (OSError, ValueError):
        return None


class Caller:
    def __init__(self, meter: Meter, guard: Guard, env: dict | None = None):
        self.meter, self.guard = meter, guard
        self.env = os.environ if env is None else env
        self._mock_state: dict[str, dict[str, list[str]]] = {}

    def call(self, route: Route, role: Role, prompt: str, meta: dict[str, str]) -> Reply:
        meta = {k: str(v)[:300] for k, v in meta.items()} | {"route": route.name, "role": role.name}
        if route.kind == "openai":
            return self._openai(route, role, prompt, meta)
        if route.kind == "mock":
            return self._mock(route, role, prompt, meta)
        return self._cli(route, role, prompt, meta)

    # --- openai-compatible (OpenRouter, llama.cpp server, Ollama /v1, vLLM) ---
    def _openai(self, route: Route, role: Role, prompt: str, meta: dict) -> Reply:
        key = self.env.get(route.key_env) if route.key_env else None
        if route.key_env and not key:
            raise RouteError(route.name, f"env {route.key_env} is not set")
        payload = {"model": role.model, "messages": [{"role": "user", "content": prompt}],
                   "max_tokens": role.max_tokens, "temperature": role.temperature, **route.extra_body}
        req = json.dumps(payload).encode()
        wc = self.guard.before(route, role.model, len(req), role.max_tokens)  # raises before any byte is sent
        u = urllib.parse.urlsplit(route.base_url + "/chat/completions")
        conn_cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        headers = {"content-type": "application/json"}
        if key:
            headers["authorization"] = f"Bearer {key}"
        pid = _pid(route)
        c0 = cpu_ms_of(pid) if pid else None
        t0 = time.monotonic()
        raw, status, ttfb = b"", 0, None
        try:
            c = conn_cls(u.hostname, u.port, timeout=route.timeout_s)
            c.request("POST", u.path, body=req, headers=headers)
            resp = c.getresponse()
            ttfb = int((time.monotonic() - t0) * 1000)
            raw, status = resp.read(), resp.status
            c.close()
        except (OSError, http.client.HTTPException) as e:
            err = type(e).__name__
        else:
            err = None
        lat = int((time.monotonic() - t0) * 1000)
        c1 = cpu_ms_of(pid) if pid else None
        rec = self.meter.record(provider=route.provider[:80], provider_kind="hosted" if route.paid else "self-hosted",
                                kind=kind_for(u.path), request_bytes=req, response_bytes=raw if status else None,
                                status=status, latency_ms=lat, ttfb_ms=ttfb, stream=False, model_hint=role.model,
                                cpu_ms=(c1 - c0) if c0 is not None and c1 is not None else None, meta=meta)
        reported = rec["cost"]["usd"] if rec["cost"]["basis"] == "provider-reported" else None
        charged = self.guard.after(route, role.model, wc, reported, rec["id"])  # booked even when the call failed
        if err:
            raise RouteError(route.name, f"transport error {err}")
        if status != 200:
            raise RouteError(route.name, f"HTTP {status}: {_redact(raw[:300].decode('utf-8', 'replace'), key)}")
        try:
            text = json.loads(raw)["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError):
            raise RouteError(route.name, "response has no choices[0].message.content") from None
        return Reply(text, rec, str(charged) if route.paid else None)

    # --- mock: scripted replies for tests and offline demos; never paid ---
    def _mock(self, route: Route, role: Role, prompt: str, meta: dict) -> Reply:
        st = self._mock_state.get(route.name)
        if st is None:
            st = json.loads(Path(route.script).read_text()) if route.script else {}
            self._mock_state[route.name] = st
        queue = st.get(role.name) or []
        if not queue:
            raise RouteError(route.name, f"mock script has no reply left for {role.name}")
        text = queue.pop(0)
        req, resp = prompt.encode(), text.encode()
        self.guard.before(route, role.model, len(req), role.max_tokens)
        rec = self.meter.record(provider="mock", provider_kind="native", kind="other", request_bytes=req, response_bytes=resp,
                                status=200, latency_ms=0, ttfb_ms=0, stream=False, model_hint=role.model, meta=meta | {"mock": "true"})
        return Reply(text, rec, None)

    # --- native CLI harness stub: prompt on stdin, answer on stdout. Optional; documented in README. ---
    def _cli(self, route: Route, role: Role, prompt: str, meta: dict) -> Reply:
        self.guard.before(route, role.model, len(prompt.encode()), role.max_tokens)
        argv = [a.replace("{model}", role.model) for a in route.command]
        r0 = resource.getrusage(resource.RUSAGE_CHILDREN)
        t0 = time.monotonic()
        env = {k: v for k, v in self.env.items() if k in ("PATH", "HOME", "LANG", "TERM")}
        try:
            p = subprocess.run(argv, input=prompt, capture_output=True, text=True, timeout=route.timeout_s, env=env)
            out, status = p.stdout, (200 if p.returncode == 0 else 500)
        except (OSError, subprocess.TimeoutExpired) as e:
            out, status = "", 0
            err = type(e).__name__
        else:
            err = None
        lat = int((time.monotonic() - t0) * 1000)
        r1 = resource.getrusage(resource.RUSAGE_CHILDREN)
        cpu = int(((r1.ru_utime + r1.ru_stime) - (r0.ru_utime + r0.ru_stime)) * 1000)
        rec = self.meter.record(provider=route.provider[:80], provider_kind="native", kind="other", request_bytes=prompt.encode(),
                                response_bytes=out.encode() if status else None, status=status, latency_ms=lat, ttfb_ms=None,
                                stream=False, model_hint=role.model, cpu_ms=cpu, meta=meta | {"adapter": "cli"})
        if err or status != 200:
            raise RouteError(route.name, f"cli failed: {err or 'exit ' + str(p.returncode)}")
        return Reply(out, rec, None)
