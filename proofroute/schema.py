"""Job, bid, receipt and verdict objects: build, sign, validate, verify.

All four are plain JSON. Each carries `id` = digest(kind, core) and `sig` =
ed25519 over the same tagged bytes, by the DID named in the object.
Validation fails closed: unknown fields, missing fields and non-canonical
amounts are errors, not defaults.
"""
from __future__ import annotations

import re
from typing import Any, Callable

import aimeter.record as meter_record

from . import canon, keys

ASSETS = {"USDC-sim": 6, "FLOP-testnet": 18}  # no real-money asset exists in v0
AMOUNT_RE = re.compile(r"^(0|[1-9][0-9]{0,35})$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
TX_RE = re.compile(r"^0x[0-9a-f]{64}$")
PATH_RE = re.compile(r"^[a-z0-9_]{1,40}(/[a-z0-9_]{1,40}){0,3}\.py$")
JOB_TYPES = {"code-fix/python-pytest"}
VENUES = {"local", "flop-testnet", "openai-compatible", "mock"}
MAX_FILE = 64_000
MAX_FILES = 16


class SchemaError(ValueError):
    def __init__(self, path: str, why: str):
        super().__init__(f"{path}: {why}")
        self.path, self.why = path, why


V = Callable[[Any, str], None]


def _str(maxlen: int, rx: re.Pattern | None = None) -> V:
    def f(v, p):
        if not isinstance(v, str) or not (1 <= len(v) <= maxlen) or (rx and not rx.fullmatch(v)):
            raise SchemaError(p, "bad string")
    return f


def _int(lo: int = 0, hi: int = 2**53) -> V:
    def f(v, p):
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise SchemaError(p, f"expected int in [{lo},{hi}]")
    return f


def _opt(inner: V) -> V:
    def f(v, p):
        if v is not None:
            inner(v, p)
    return f


def _bool(v, p):
    if not isinstance(v, bool):
        raise SchemaError(p, "expected bool")


def _did(v, p):
    if not isinstance(v, str) or not keys.DID_RE.fullmatch(v):
        raise SchemaError(p, "expected ed25519 did:key")


def _hex(v, p):
    if not isinstance(v, str) or not HEX64.fullmatch(v):
        raise SchemaError(p, "expected 64 lowercase hex")


def _money(v, p):
    _obj({"asset": _enum(set(ASSETS)), "amount": _str(36, AMOUNT_RE)})(v, p)


def _enum(allowed: set) -> V:
    def f(v, p):
        if v not in allowed:
            raise SchemaError(p, f"expected one of {sorted(allowed)}")
    return f


def _files(v, p):
    if not isinstance(v, dict) or not 1 <= len(v) <= MAX_FILES:
        raise SchemaError(p, f"expected 1..{MAX_FILES} files")
    for k, x in v.items():
        if not PATH_RE.fullmatch(k) or ".." in k:
            raise SchemaError(f"{p}.{k}", "bad relative .py path")
        if not isinstance(x, str) or len(x) > MAX_FILE:
            raise SchemaError(f"{p}.{k}", f"file must be a string <= {MAX_FILE} chars")


def _obj(fields: dict[str, V]) -> V:
    def f(v, p):
        if not isinstance(v, dict):
            raise SchemaError(p, "expected object")
        extra = set(v) - set(fields)
        if extra:
            raise SchemaError(p, f"unknown fields {sorted(extra)}")
        for k, fn in fields.items():
            if k not in v:
                raise SchemaError(f"{p}.{k}", "missing")
            fn(v[k], f"{p}.{k}")
    return f


def _rail(v, p):
    if not isinstance(v, dict) or v.get("kind") not in ("local", "flop-testnet-channel", "none"):
        raise SchemaError(p, "rail.kind must be local | flop-testnet-channel | none")
    if v["kind"] == "flop-testnet-channel":
        _obj({"kind": _str(30), "channel": _str(66, TX_RE), "settle_tx": _str(66, TX_RE), "miner": _str(60), "verified_turns": _int(0, 10**6)})(v, p)
    else:
        _obj({"kind": _str(30)})(v, p)


def _meter(v, p):
    """The receipt reuses the aimeter record verbatim: tokens, bytes, latency, FLOPs, USD, signed by the meter."""
    try:
        meter_record.validate(v)
    except (meter_record.RecordError, ValueError) as e:
        raise SchemaError(p, f"meter record invalid: {e}") from None


SHAPES: dict[str, V] = {
    "job": _obj({
        "v": _enum({"proofroute.job/0"}), "id": _hex, "sig": _str(86, keys.SIG_RE),
        "type": _enum(JOB_TYPES), "poster": _did, "nonce": _int(0, 2**53), "created_ms": _int(), "deadline_ms": _int(),
        "task": _obj({"instructions": _str(4000), "target": _str(200, PATH_RE), "files": _files, "visible_tests": _files}),
        "bar": _obj({"kind": _enum({"pytest-all-pass"}), "suite_sha256": _hex, "baseline_must_fail": _bool, "timeout_s": _int(1, 600)}),
        "max_price": _money,
    }),
    "bid": _obj({
        "v": _enum({"proofroute.bid/0"}), "id": _hex, "sig": _str(86, keys.SIG_RE),
        "job": _hex, "provider": _did, "venue": _enum(VENUES), "model": _str(120), "price": _money,
        "expires_ms": _int(), "created_ms": _int(),
    }),
    "receipt": _obj({
        "v": _enum({"proofroute.receipt/0"}), "id": _hex, "sig": _str(86, keys.SIG_RE),
        "job": _hex, "bid": _hex, "provider": _did, "venue": _enum(VENUES), "model": _str(120),
        "result_sha256": _hex, "meter": _meter,
        "cost": _obj({"price": _money, "basis": _enum({"bid", "flop-channel-escrow", "self-hosted"})}),
        "rail": _rail, "ts_ms": _int(),
    }),
    "verdict": _obj({
        "v": _enum({"proofroute.verdict/0"}), "id": _hex, "sig": _str(86, keys.SIG_RE),
        "job": _hex, "receipt": _hex, "verifier": _did, "pass": _bool, "baseline_failed": _bool,
        "suite_sha256": _hex, "tests_passed": _int(0, 10**6), "tests_failed": _int(0, 10**6),
        "reason": _str(200), "duration_ms": _int(), "ts_ms": _int(),
    }),
}
SIGNER = {"job": "poster", "bid": "provider", "receipt": "provider", "verdict": "verifier"}


def sign(kind: str, body: dict, key: keys.SigningKey) -> dict:
    """Return body + id + sig. The signer field must already name key.did."""
    obj = dict(body)
    if obj.get(SIGNER[kind]) != key.did:
        raise SchemaError(SIGNER[kind], "signer field does not match key")
    obj.pop("sig", None)
    obj.pop("id", None)
    h = canon.digest(kind, obj)
    obj["id"] = h
    obj["sig"] = key.sign(canon.TAGS[kind] + canon.canonical(obj | {"id": h}).encode())
    return obj


def validate(kind: str, obj: Any) -> dict:
    """Shape + id + signature. Raises SchemaError on any failure."""
    SHAPES[kind](obj, f"${kind}")
    core = canon.core(obj)
    if canon.digest(kind, core) != obj["id"]:
        raise SchemaError(f"${kind}.id", "id does not match content")
    msg = canon.TAGS[kind] + canon.canonical(core | {"id": obj["id"]}).encode()
    if not keys.verify(obj[SIGNER[kind]], obj["sig"], msg):
        raise SchemaError(f"${kind}.sig", "bad signature")
    if kind == "job" and obj["deadline_ms"] <= obj["created_ms"]:
        raise SchemaError("$job.deadline_ms", "deadline must be after created_ms")
    if kind == "job" and obj["task"]["target"] not in obj["task"]["files"]:
        raise SchemaError("$job.task.target", "target must be one of task.files")
    if kind == "receipt" and obj["meter"]["model"] != obj["model"]:
        raise SchemaError("$receipt.model", "must equal meter.model")
    if kind == "job" and set(obj["task"]["files"]) & set(obj["task"]["visible_tests"]):
        raise SchemaError("$job.task", "files and visible_tests must not share a path")
    return obj


def suite_sha256(visible: dict[str, str], hidden: dict[str, str]) -> str:
    """Commitment to the full test suite the verifier will run."""
    return canon.digest("suite", {"visible": visible, "hidden": hidden})
