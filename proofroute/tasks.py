"""Load code-fix tasks from proofroute/codefix/<id>/ (or $PROOFROUTE_TASKS) and turn one into a signed job."""
from __future__ import annotations

import json
import os
import re
import secrets
import time
from pathlib import Path

from . import keys, schema

ROOT = Path(os.environ.get("PROOFROUTE_TASKS") or Path(__file__).resolve().parent / "codefix")


def load(task_dir: Path) -> dict:
    t = json.loads((task_dir / "task.json").read_text())
    files = {t["target"]: (task_dir / t["target"]).read_text()}
    visible = {p.name: p.read_text() for p in sorted(task_dir.glob("test_*.py"))}
    hidden = {f"test_hidden_{i}.py": p.read_text() for i, p in enumerate(sorted((task_dir / "hidden").glob("test_*.py")))}
    return {"id": t["id"], "instructions": t["instructions"], "target": t["target"], "files": files, "visible": visible, "hidden": hidden}


def all_tasks(root: Path = ROOT) -> list[dict]:
    return [load(d) for d in sorted(root.iterdir()) if (d / "task.json").is_file()]


def make_job(task: dict, poster: keys.SigningKey, max_price: dict, deadline_s: int = 3600, timeout_s: int = 60) -> dict:
    now = int(time.time() * 1000)
    body = {
        "v": "proofroute.job/0", "type": "code-fix/python-pytest", "poster": poster.did,
        "nonce": secrets.randbelow(2**53), "created_ms": now, "deadline_ms": now + deadline_s * 1000,
        "task": {"instructions": task["instructions"], "target": task["target"], "files": task["files"], "visible_tests": task["visible"]},
        "bar": {"kind": "pytest-all-pass", "suite_sha256": schema.suite_sha256(task["visible"], task["hidden"]),
                "baseline_must_fail": True, "timeout_s": timeout_s},
        "max_price": max_price,
    }
    return schema.sign("job", body, poster)


def prompt_for(job: dict) -> str:
    t = job["task"]
    tests = "\n\n".join(f"# {name}\n{text}" for name, text in t["visible_tests"].items())
    return (f"Fix the bug in {t['target']}.\n\nTask: {t['instructions']}\n\n"
            f"Current {t['target']}:\n```python\n{t['files'][t['target']]}```\n\n"
            f"Some of the tests it must pass (more are hidden):\n```python\n{tests}```\n\n"
            f"Reply with only the complete corrected {t['target']} in one ```python code block. No explanation. /no_think")


FENCE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.S)


def extract_code(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    blocks = FENCE.findall(text)
    if blocks:
        return max(blocks, key=len).strip() + "\n"
    return text.strip() + "\n" if text.strip() else ""
