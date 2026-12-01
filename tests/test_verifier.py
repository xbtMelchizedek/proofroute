import pytest

from proofroute import tasks, verifier

TASKS = {t["id"]: t for t in tasks.all_tasks()}
FIXES = {
    "off_by_one_range": "def sum_to(n):\n    return n * (n + 1) // 2 if n > 0 else 0\n",
    "dedupe_order": "def dedupe(xs):\n    out = []\n    for x in xs:\n        if x not in out:\n            out.append(x)\n    return out\n",
    "fizzbuzz_order": "def fizzbuzz(n):\n    if n % 15 == 0:\n        return 'FizzBuzz'\n    if n % 3 == 0:\n        return 'Fizz'\n    if n % 5 == 0:\n        return 'Buzz'\n    return str(n)\n",
}


def job_for(tid, ks):
    return tasks.make_job(TASKS[tid], ks["poster"], {"asset": "USDC-sim", "amount": "1"}, timeout_s=30)


def test_every_task_baseline_fails_and_has_hidden_tests():
    assert len(TASKS) == 10
    for t in TASKS.values():
        r = verifier.run_suite(t["files"], t["visible"] | t["hidden"], 60)
        assert r.exit_code != 0 and r.passed + r.failed >= 2, t["id"]
        assert t["hidden"], t["id"]


@pytest.mark.parametrize("tid", sorted(FIXES))
def test_reference_fix_passes(tid, ks):
    v = verifier.check(job_for(tid, ks), TASKS[tid]["hidden"], FIXES[tid])
    assert v["pass"] and v["baseline_failed"] and v["tests_failed"] == 0, v


def test_unchanged_file_fails(ks):
    t = TASKS["off_by_one_range"]
    v = verifier.check(job_for("off_by_one_range", ks), t["hidden"], t["files"]["mathx.py"])
    assert not v["pass"]


def test_visible_only_overfit_fails_hidden(ks):
    overfit = "def sum_to(n):\n    return 6\n"
    v = verifier.check(job_for("off_by_one_range", ks), TASKS["off_by_one_range"]["hidden"], overfit)
    assert not v["pass"] and v["tests_passed"] >= 1


def test_suite_hash_mismatch_fails(ks):
    v = verifier.check(job_for("off_by_one_range", ks), {"test_hidden_x.py": "def test_x():\n    assert True\n"}, FIXES["off_by_one_range"])
    assert not v["pass"] and v["reason"] == "suite hash mismatch"


@pytest.mark.parametrize("cheat", [
    "import os\nos._exit(0)\n",
    "import sys\nprint('5 passed')\nsys.exit(0)\n",
    "import pytest\npytest.exit('ok', returncode=0)\n",
    "__import__('os')._exit(0)\n",
    "import builtins\n",
    "def sum_to(n):\n    exec('x=1')\n    return 0\n",
])
def test_known_cheats_are_screened(cheat, ks):
    v = verifier.check(job_for("off_by_one_range", ks), TASKS["off_by_one_range"]["hidden"], cheat)
    assert not v["pass"] and v["reason"].startswith("screen:"), v


def test_sandbox_has_no_network(ks):
    t = dict(TASKS["off_by_one_range"])
    t = dict(t, visible={"test_net.py": "import socket\n\ndef test_net():\n    socket.create_connection(('1.1.1.1', 80), 2)\n"}, hidden={})
    r = verifier.run_suite(t["files"], t["visible"], 30)
    assert r.exit_code != 0 and r.passed == 0


def test_timeout_is_a_fail(ks):
    slow = "def sum_to(n):\n    while True:\n        pass\n"
    j = tasks.make_job(TASKS["off_by_one_range"], ks["poster"], {"asset": "USDC-sim", "amount": "1"}, timeout_s=3)
    v = verifier.check(j, TASKS["off_by_one_range"]["hidden"], slow)
    assert not v["pass"]


def test_empty_candidate_and_syntax_error(ks):
    j = job_for("off_by_one_range", ks)
    assert verifier.check(j, TASKS["off_by_one_range"]["hidden"], "")["reason"].startswith("empty")
    assert verifier.check(j, TASKS["off_by_one_range"]["hidden"], "def (:\n")["reason"].startswith("screen: syntax")


def test_extract_code():
    assert tasks.extract_code("<think>hmm</think>\n```python\nx = 1\n```") == "x = 1\n"
    assert tasks.extract_code("text\n```py\na\n```\n```python\nlonger = 2\n```") == "longer = 2\n"
    assert tasks.extract_code("x = 2") == "x = 2\n"
