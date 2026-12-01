import copy

import pytest

from proofroute import schema, tasks
from tests.conftest import Scripted

T = next(t for t in tasks.all_tasks() if t["id"] == "off_by_one_range")
FIX = "def sum_to(n):\n    return n * (n + 1) // 2 if n > 0 else 0\n"


def job(ks, **kw):
    return tasks.make_job(T, ks["poster"], kw.get("max_price", {"asset": "USDC-sim", "amount": "1000000"}))


def test_job_roundtrip_and_tamper(ks):
    j = job(ks)
    schema.validate("job", j)
    j2 = copy.deepcopy(j)
    j2["max_price"]["amount"] = "2000000"
    with pytest.raises(schema.SchemaError, match="id"):
        schema.validate("job", j2)


def test_job_rejects_bad_paths_and_overlap(ks):
    t = dict(T, files={"../evil.py": "x"})
    with pytest.raises(schema.SchemaError):
        schema.validate("job", tasks.make_job(t, ks["poster"], {"asset": "USDC-sim", "amount": "1"}))
    t = dict(T, visible={"mathx.py": "x"})
    with pytest.raises(schema.SchemaError, match="share a path"):
        schema.validate("job", tasks.make_job(t, ks["poster"], {"asset": "USDC-sim", "amount": "1"}))


def test_only_known_assets_and_canonical_amounts(ks):
    for bad in ({"asset": "USD", "amount": "1"}, {"asset": "USDC-sim", "amount": "01"}, {"asset": "USDC-sim", "amount": "-1"}, {"asset": "USDC-sim", "amount": "1.5"}):
        with pytest.raises(schema.SchemaError):
            schema.validate("job", job(ks, max_price=bad))


def test_signer_must_match(ks):
    j = job(ks)
    body = {k: v for k, v in j.items() if k not in ("id", "sig")}
    with pytest.raises(schema.SchemaError, match="signer"):
        schema.sign("job", body, ks["other"])
    forged = schema.sign("job", dict(body, poster=ks["other"].did), ks["other"])
    forged["poster"] = ks["poster"].did
    with pytest.raises(schema.SchemaError):
        schema.validate("job", forged)


def test_receipt_embeds_valid_meter_record(ks):
    j = job(ks)
    p = Scripted(ks["provider"], FIX)
    b = p.bid(j)
    c = p.complete("x", 10)
    body = {"v": "proofroute.receipt/0", "job": j["id"], "bid": b["id"], "provider": ks["provider"].did, "venue": "mock",
            "model": c.meter["model"], "result_sha256": "0" * 64, "meter": c.meter, "cost": {"price": c.price, "basis": "bid"},
            "rail": {"kind": "local"}, "ts_ms": 1}
    schema.validate("receipt", schema.sign("receipt", body, ks["provider"]))
    bad = copy.deepcopy(body)
    bad["meter"]["tokens"]["out"] = 999  # breaks the meter's own signature
    with pytest.raises(schema.SchemaError, match="meter record invalid"):
        schema.validate("receipt", schema.sign("receipt", bad, ks["provider"]))
    with pytest.raises(schema.SchemaError, match="meter.model"):
        schema.validate("receipt", schema.sign("receipt", dict(body, model="other"), ks["provider"]))


def test_domain_separation():
    from proofroute import canon
    assert canon.digest("job", {"a": 1}) != canon.digest("receipt", {"a": 1})
    with pytest.raises(canon.CanonError):
        canon.digest("nope", {})
    with pytest.raises(canon.CanonError):
        canon.canonical({"a": 0.1})
