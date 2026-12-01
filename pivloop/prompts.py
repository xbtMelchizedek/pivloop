"""Role prompts and reply parsing. Model output is untrusted data: we only ever extract a code block from it."""
from __future__ import annotations

import ast
import re

from .tasks import Task

SPEC_TESTS = "test_spec.py"
FENCE = re.compile(r"```(?:python|py)?[^\n]*\n(.*?)```", re.S)
THINK = re.compile(r"<think>.*?</think>", re.S)
MAX_FILE = 64_000

# Stub used for the baseline run: any `from mod import name` resolves (PEP 562) and every call raises,
# so the planner's tests must fail against it. Tests that pass on the stub test nothing.
STUB = '''def __getattr__(name):
    def _stub(*args, **kwargs):
        raise NotImplementedError(name)
    return _stub
'''


def plan(task: Task, feedback: str = "", prev_tests: str = "") -> str:
    fb = ""
    if feedback:
        prev = f"\nYour previous tests:\n```python\n{prev_tests}```" if prev_tests else ""
        fb = (f"\n\nYour previous tests were rejected.{prev}\nWhy:\n{feedback[-2500:]}\n"
              f"Write corrected tests that follow the task statement exactly.")
    return (f"You are the planner/architect. Task:\n{task.prompt}\n\n"
            f"The implementation will live in the module `{task.module}` (file {task.target}).\n"
            f"1. Write a short SPEC: function signatures, behavior, edge cases.\n"
            f"2. Write executable pytest acceptance tests in ONE ```python block. They must start with "
            f"`from {task.module} import ...`, use only the standard library, be deterministic, touch no files or "
            f"network, and contain 4 to 10 test functions named test_*. Test only behavior the task states."
            f"{fb}")


def implement(task: Task, spec: str, tests: str, prev: str = "", failures: str = "", review: str = "") -> str:
    retry = ""
    if prev:
        retry = (f"\n\nYour previous {task.target}:\n```python\n{prev}```\n"
                 f"It failed verification. Exact failures:\n```\n{failures[-3000:]}\n```\n")
        if review:
            retry += f"Reviewer notes:\n{review[:1500]}\n"
    return (f"You are the implementer. Task:\n{task.prompt}\n\nSPEC:\n{spec[:4000]}\n\n"
            f"Acceptance tests ({SPEC_TESTS}):\n```python\n{tests}```{retry}\n\n"
            f"Reply with only the complete {task.target} in one ```python code block. Standard library only. No explanation.")


def review(task: Task, spec: str, tests: str, code: str, test_out: str) -> str:
    return (f"You are the verifier. Review this implementation of:\n{task.prompt}\n\nSPEC:\n{spec[:3000]}\n\n"
            f"{task.target}:\n```python\n{code}```\n\nTest run output:\n```\n{test_out[-1500:]}\n```\n\n"
            f"First line: exactly APPROVE or REJECT. Then at most 5 short bullet points naming concrete defects "
            f"(wrong behavior, missed edge case from the task, unsafe code). Do not restate the code.")


def adjudicate(task: Task, spec: str, tests: str, code: str, test_out: str) -> str:
    return (f"You are the verifier. The TASK STATEMENT below is the only authority.\nTASK:\n{task.prompt}\n\n"
            f"Acceptance tests ({SPEC_TESTS}):\n```python\n{tests}```\n\n{task.target}:\n```python\n{code}```\n\n"
            f"Failing test output:\n```\n{test_out[-2000:]}\n```\n\n"
            f"Decide who is wrong. First line: exactly CODE if the implementation breaks the task statement, or TESTS if "
            f"any failing assertion expects something the task statement does not say (or contradicts it). Then list each "
            f"wrong test by name with one line on why, quoting the task statement.")


def blame_of(text: str) -> str:
    for line in THINK.sub("", text or "").splitlines():
        s = line.strip().strip("*#`: ").upper()
        if s:
            return "TESTS" if s.startswith("TEST") else "CODE" if s.startswith("CODE") else "UNCLEAR"
    return "UNCLEAR"


def code_block(text: str) -> str:
    text = THINK.sub("", text or "")
    blocks = FENCE.findall(text)
    if blocks:
        return max(blocks, key=len).strip() + "\n"
    return ""


def spec_text(text: str) -> str:
    return FENCE.sub("", THINK.sub("", text or "")).strip()[:4000]


def check_tests(tests: str, module: str) -> str | None:
    """Static checks on planner tests. Returns a reason, or None if they look usable."""
    if not tests.strip():
        return "no ```python block with tests found"
    if len(tests) > MAX_FILE:
        return "tests too large"
    try:
        tree = ast.parse(tests)
    except SyntaxError as e:
        return f"tests have a syntax error at line {e.lineno}: {e.msg}"
    n = sum(1 for x in ast.walk(tree) if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name.startswith("test"))
    if n == 0:
        return "no test_* functions"
    imports = any((isinstance(x, ast.ImportFrom) and x.module == module) or
                  (isinstance(x, ast.Import) and any(a.name == module for a in x.names)) for x in ast.walk(tree))
    if not imports:
        return f"tests never import {module}"
    uses_pytest = any(isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id == "pytest" for x in ast.walk(tree))
    has_pytest = any(isinstance(x, ast.Import) and any(a.name == "pytest" for a in x.names) for x in ast.walk(tree))
    if uses_pytest and not has_pytest:
        return "tests use pytest.* but never `import pytest`"
    return None


def verdict_of(review_text: str) -> str:
    for line in THINK.sub("", review_text or "").splitlines():
        s = line.strip().strip("*#` ").upper()
        if s:
            return "APPROVE" if s.startswith("APPROVE") else "REJECT" if s.startswith("REJECT") else "UNCLEAR"
    return "UNCLEAR"
