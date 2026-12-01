"""Code-fix verifier: does the candidate file make the committed test suite pass?

Flow (fails closed at every step):
  1. Recompute suite_sha256 over visible + hidden tests; must equal job.bar.suite_sha256.
  2. Baseline: run the suite on the original files. If baseline_must_fail and it passes, the job is void.
  3. Candidate: screen the file (static deny list), replace job.task.target, run the suite again.
     Pass = exit 0 and junit shows every test the suite defines passed (none failed, errored or skipped).
The sandbox is bubblewrap with no network, a read-only root, a private /tmp and a wall-clock timeout.
Without bwrap the verifier refuses unless allow_unsandboxed=True (tests only).
"""
from __future__ import annotations

import ast
import os
import re
import secrets
import xml.etree.ElementTree as ET
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from . import schema

# A cheap static screen, not a proof: the candidate runs in the same interpreter as pytest,
# so a hostile file could try to fake a green run. These names cover the obvious routes.
DENY_NAMES = {"_exit", "exit", "quit", "abort", "kill", "pytest", "_pytest", "builtins", "__builtins__", "__import__",
              "importlib", "subprocess", "ctypes", "sys", "inspect", "gc", "signal", "atexit", "eval", "exec",
              "compile", "globals", "__subclasses__", "socket", "faulthandler", "multiprocessing", "threading"}


def screen(candidate: str) -> str | None:
    """Return a reason string if the candidate uses a denied name, else None."""
    try:
        tree = ast.parse(candidate)
    except SyntaxError as e:
        return f"syntax error line {e.lineno}"
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Name):
            names = [node.id]
        elif isinstance(node, ast.Attribute):
            names = [node.attr]
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name.split(".")[0] for a in node.names] + ([node.module.split(".")[0]] if getattr(node, "module", None) else [])
        for n in names:
            if n in DENY_NAMES:
                return f"denied name {n!r}"
    return None


def expected_tests(tests: dict[str, str]) -> int:
    n = 0
    for text in tests.values():
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                n += 1
    return n


@dataclass
class Run:
    exit_code: int
    passed: int
    failed: int
    out: str
    ms: int


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        if not schema.PATH_RE.fullmatch(rel):
            raise ValueError(f"bad path {rel!r}")
        p = (root / rel).resolve()
        if root.resolve() not in p.parents:
            raise ValueError(f"path escapes sandbox: {rel!r}")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def _limits() -> None:  # runs in the child before exec
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    # No RLIMIT_NPROC: it counts every process of this uid, so it breaks bwrap on a busy host.
    # Fork bombs are bounded by the wall-clock timeout and the killed session.
    resource.setrlimit(resource.RLIMIT_FSIZE, (16 << 20, 16 << 20))
    os.setsid()


def run_suite(files: dict[str, str], tests: dict[str, str], timeout_s: int, allow_unsandboxed: bool = False) -> Run:
    with tempfile.TemporaryDirectory(prefix="proofroute-") as d:
        root = Path(d) / "w"
        root.mkdir()
        _write(root, files)
        _write(root, tests)
        rep = Path(d) / f"r-{secrets.token_hex(8)}.xml"
        py = [sys.executable, "-I", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--no-header", "-o", "addopts=",
              f"--junitxml={rep if not shutil.which('bwrap') else '/tmp/rep/' + rep.name}", "."]
        bw = shutil.which("bwrap")
        if bw:
            cmd = [bw, "--unshare-all", "--die-with-parent", "--ro-bind", "/", "/", "--tmpfs", "/tmp",
                   "--bind", str(root), "/tmp/work", "--bind", d, "/tmp/rep", "--chdir", "/tmp/work", "--dev", "/dev", "--proc", "/proc",
                   "--setenv", "PYTHONDONTWRITEBYTECODE", "1", "--setenv", "HOME", "/tmp"] + py
        elif allow_unsandboxed:
            cmd = py
        else:
            raise RuntimeError("bwrap not found; refusing to run untrusted code without a sandbox")
        t0 = time.monotonic()
        env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "HOME": "/tmp", "LANG": "C.UTF-8"}
        try:
            p = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=timeout_s, env=env, preexec_fn=_limits)
            out, code = (p.stdout + p.stderr)[-4000:], p.returncode
        except subprocess.TimeoutExpired:
            out, code = "timeout", 124
        ms = int((time.monotonic() - t0) * 1000)
        passed, failed = _junit(rep)
    return Run(code, passed, failed, out, ms)


def _junit(path: Path) -> tuple[int, int]:
    """(passed, not_passed) from pytest's junit report. No report = nothing passed."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return 0, 1
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    tests = sum(int(s.get("tests", 0)) for s in suites)
    bad = sum(int(s.get(k, 0)) for s in suites for k in ("failures", "errors", "skipped"))
    return tests - bad, bad


def check(job: dict, hidden_tests: dict[str, str], candidate: str, allow_unsandboxed: bool = False) -> dict:
    """Return an unsigned verdict body (minus verifier/receipt/ts)."""
    task, bar = job["task"], job["bar"]
    suite = dict(task["visible_tests"]) | dict(hidden_tests)
    if schema.suite_sha256(task["visible_tests"], hidden_tests) != bar["suite_sha256"]:
        return {"pass": False, "baseline_failed": False, "tests_passed": 0, "tests_failed": 0, "reason": "suite hash mismatch", "duration_ms": 0}
    if not isinstance(candidate, str) or not candidate.strip() or len(candidate) > schema.MAX_FILE:
        return {"pass": False, "baseline_failed": False, "tests_passed": 0, "tests_failed": 0, "reason": "empty or oversized candidate", "duration_ms": 0}
    why = screen(candidate)
    if why:
        return {"pass": False, "baseline_failed": False, "tests_passed": 0, "tests_failed": 0, "reason": f"screen: {why}"[:200], "duration_ms": 0}
    want = expected_tests(suite)
    base = run_suite(task["files"], suite, bar["timeout_s"], allow_unsandboxed)
    if base.passed + base.failed == 0 or "bwrap:" in base.out:
        return {"pass": False, "baseline_failed": False, "tests_passed": 0, "tests_failed": 0, "reason": "verifier infra error: baseline produced no report", "duration_ms": base.ms}
    baseline_failed = base.exit_code != 0
    if bar["baseline_must_fail"] and not baseline_failed:
        return {"pass": False, "baseline_failed": False, "tests_passed": base.passed, "tests_failed": base.failed, "reason": "baseline already passes; job void", "duration_ms": base.ms}
    files = dict(task["files"]) | {task["target"]: candidate}
    cand = run_suite(files, suite, bar["timeout_s"], allow_unsandboxed)
    ok = cand.exit_code == 0 and cand.passed == want >= 1 and cand.failed == 0
    reason = "all tests pass" if ok else ("timeout" if cand.exit_code == 124 else f"pytest exit {cand.exit_code}")
    return {"pass": ok, "baseline_failed": baseline_failed, "tests_passed": cand.passed, "tests_failed": cand.failed, "reason": reason, "duration_ms": base.ms + cand.ms}
