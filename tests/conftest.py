import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SENTINEL = "sk-or-v1-" + "TESTSENTINEL" * 3  # fake; asserts below prove it never reaches a file


class FakeOpenAI:
    """Loopback OpenAI-compatible server. replies: list of (status, text, usage) consumed in order."""

    def __init__(self, replies):
        self.replies, self.requests = list(replies), []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers["content-length"]))
                outer.requests.append({"path": self.path, "auth": self.headers.get("authorization"), "body": json.loads(body)})
                status, text, usage = outer.replies.pop(0) if outer.replies else (500, "no reply", None)
                if status == 200:
                    resp = {"id": "x", "model": json.loads(body)["model"], "choices": [{"message": {"role": "assistant", "content": text}}]}
                    if usage:
                        resp["usage"] = usage
                    raw = json.dumps(resp).encode()
                else:
                    raw = json.dumps({"error": {"message": text}}).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/v1"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


@pytest.fixture
def fake():
    made = []

    def mk(replies):
        f = FakeOpenAI(replies)
        made.append(f)
        return f
    yield mk
    for f in made:
        f.close()


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("PIVLOOP_KEYS", str(tmp_path / "keys"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for k in ("MAX_USD_PER_RUN", "MAX_USD_PER_DAY", "OPENROUTER_API_KEY", "PIVLOOP_SPEND_LEDGER"):
        monkeypatch.delenv(k, raising=False)
    import pivloop.cli as cli
    monkeypatch.setattr(cli, "KEYDIR", tmp_path / "keys")
    return tmp_path


def py(code: str) -> str:
    return f"```python\n{code}\n```"


ADD_TESTS = py("from adder import add\n\ndef test_small():\n    assert add(1, 2) == 3\n\ndef test_neg():\n    assert add(-1, 1) == 0\n")
ADD_GOOD = py("def add(a, b):\n    return a + b\n")
ADD_BAD = py("def add(a, b):\n    return a - b\n")
TASK = 'id = "adder"\ntarget = "adder.py"\nprompt = "Write add(a, b) returning the sum."\n'
TASK_HIDDEN = TASK + '[hidden]\n"test_hidden_adder.py" = """\nfrom adder import add\ndef test_big():\n    assert add(10**12, 1) == 10**12 + 1\n"""\n'


def write_mock(tmp: Path, script: dict, run_extra: str = "", spend: str = "") -> Path:
    (tmp / "script.json").write_text(json.dumps(script))
    (tmp / "task.toml").write_text(TASK_HIDDEN)
    cfg = tmp / "pivloop.toml"
    run = {"max_rounds": "3", "test_timeout_s": "20"}
    for line in run_extra.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            run[k.strip()] = v.strip()
    run_s = "\n".join(f"{k} = {v}" for k, v in run.items())
    cfg.write_text(f"""
[run]
{run_s}
{spend}
[routes.mock]
kind = "mock"
paid = false
script = "script.json"

[roles.planner]
route = "mock"
model = "mock-planner"
[roles.implementer]
route = "mock"
model = "mock-implementer"
[roles.verifier]
route = "mock"
model = "mock-verifier"
""")
    return cfg


def openai_cfg(tmp: Path, url: str, paid: bool, spend: str = "", model: str = "google/gemini-4-neon", run_extra: str = "") -> Path:
    key = 'key_env = "OPENROUTER_API_KEY"' if paid else ""
    cfg = tmp / "pivloop.toml"
    (tmp / "task.toml").write_text(TASK_HIDDEN)
    cfg.write_text(f"""
[run]
max_rounds = 2
test_timeout_s = 20
{run_extra}
{spend}
[routes.r]
kind = "openai"
paid = {str(paid).lower()}
base_url = "{url}"
{key}

[roles.planner]
route = "r"
model = "{model}"
max_tokens = 500
[roles.implementer]
route = "r"
model = "{model}"
max_tokens = 500
[roles.verifier]
route = "r"
model = "{model}"
max_tokens = 200
""")
    return cfg
