"""Canonical JSON and domain-separated hashes.

Every signed object is hashed as TAG + canonical(core) where core is the object
without its "sig" field. Tags differ by type, so a job hash can never be replayed
as a receipt hash (domain separation by type).
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

TAGS = {
    "job": b"proofroute.job/0\n",
    "bid": b"proofroute.bid/0\n",
    "receipt": b"proofroute.receipt/0\n",
    "verdict": b"proofroute.verdict/0\n",
    "request": b"proofroute.request/0\n",
    "result": b"proofroute.result/0\n",
    "suite": b"proofroute.suite/0\n",
    "ledger": b"proofroute.ledger/0\n",
}
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
MAX_DEPTH = 8


class CanonError(ValueError):
    pass


def _check(v: Any, depth: int = 0, path: str = "$") -> None:
    if depth > MAX_DEPTH:
        raise CanonError(f"{path}: nested too deep")
    if v is None or isinstance(v, (bool, str)):
        return
    if isinstance(v, int):
        # Amounts travel as strings; ints are only counters and times.
        if not -(2**63) <= v < 2**63:
            raise CanonError(f"{path}: int out of range")
        return
    if isinstance(v, float):
        raise CanonError(f"{path}: floats are not canonical, use a string")
    if isinstance(v, list):
        for i, x in enumerate(v):
            _check(x, depth + 1, f"{path}[{i}]")
        return
    if isinstance(v, dict):
        for k, x in v.items():
            if not isinstance(k, str):
                raise CanonError(f"{path}: non-string key")
            _check(x, depth + 1, f"{path}.{k}")
        return
    raise CanonError(f"{path}: unsupported type {type(v).__name__}")


def canonical(v: Any) -> str:
    """Sorted keys, compact separators, ASCII only, no floats."""
    _check(v)
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def digest(kind: str, v: Any) -> str:
    if kind not in TAGS:
        raise CanonError(f"unknown hash kind {kind!r}")
    return hashlib.sha256(TAGS[kind] + canonical(v).encode("ascii")).hexdigest()


def core(obj: dict) -> dict:
    return {k: v for k, v in obj.items() if k not in ("sig", "id")}
