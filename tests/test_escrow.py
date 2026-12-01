import copy
import json
import random

import pytest

from proofroute import escrow, market, schema, tasks
from tests.conftest import Scripted

T = next(t for t in tasks.all_tasks() if t["id"] == "off_by_one_range")
FIX = "def sum_to(n):\n    return n * (n + 1) // 2 if n > 0 else 0\n"
BAD = "def sum_to(n):\n    return 0\n"


def setup(tmp_path, ks, credits=10_000_000):
    L = escrow.Ledger(tmp_path / "l.jsonl", {ks["verifier"].did})
    L.fund(ks["poster"].did, "USDC-sim", credits, "test credits")
    return L


def run(L, ks, answer, price="100000", max_amt="1000000"):
    j = tasks.make_job(T, ks["poster"], {"asset": "USDC-sim", "amount": max_amt})
    return market.run_job(j, T["hidden"], [Scripted(ks["provider"], answer, price)], L, ks["verifier"])


def test_fee_math():
    assert escrow.fee_for(100_000) == 5_000
    assert escrow.fee_for(1) == 1          # rounds up, never a free paid job
    assert escrow.fee_for(0) == 0
    assert escrow.lock_amount(1_000_000) == 1_050_000


def test_pass_pays_provider_and_fee_refunds_rest(tmp_path, ks):
    L = setup(tmp_path, ks)
    r = run(L, ks, FIX)
    assert r["verdict"]["pass"] and r["settle"]["op"] == "release"
    s = L.state
    assert s.bal(ks["provider"].did, "USDC-sim") == 100_000
    assert s.bal(escrow.TREASURY, "USDC-sim") == 5_000
    assert s.bal(ks["poster"].did, "USDC-sim") == 10_000_000 - 105_000
    assert s.bal(f"escrow:{r['job']['id']}", "USDC-sim") == 0


def test_fail_refunds_everything(tmp_path, ks):
    L = setup(tmp_path, ks)
    r = run(L, ks, BAD)
    assert not r["verdict"]["pass"] and r["settle"]["op"] == "refund"
    assert L.state.bal(ks["poster"].did, "USDC-sim") == 10_000_000
    assert L.state.bal(ks["provider"].did, "USDC-sim") == 0


def test_no_bid_over_max_and_cancel(tmp_path, ks):
    L = setup(tmp_path, ks)
    r = run(L, ks, FIX, price="2000000")
    assert r["bid"] is None and r["settle"]["op"] == "cancel"
    assert L.state.bal(ks["poster"].did, "USDC-sim") == 10_000_000


def test_cannot_lock_without_funds(tmp_path, ks):
    L = setup(tmp_path, ks, credits=1)
    with pytest.raises(escrow.EscrowError, match="insufficient"):
        run(L, ks, FIX)


def _passed(tmp_path, ks):
    L = setup(tmp_path, ks)
    j = tasks.make_job(T, ks["poster"], {"asset": "USDC-sim", "amount": "1000000"})
    L.lock(j)
    p = Scripted(ks["provider"], FIX)
    b = p.bid(j)
    L.accept(j["id"], b)
    c = p.complete("x", 1)
    rc = schema.sign("receipt", {"v": "proofroute.receipt/0", "job": j["id"], "bid": b["id"], "provider": ks["provider"].did, "venue": "mock",
                                 "model": c.meter["model"], "result_sha256": "0" * 64, "meter": c.meter, "cost": {"price": c.price, "basis": "bid"},
                                 "rail": {"kind": "local"}, "ts_ms": 1}, ks["provider"])

    def verdict(key, ok=True, job=j["id"], receipt=rc["id"]):
        return schema.sign("verdict", {"v": "proofroute.verdict/0", "job": job, "receipt": receipt, "verifier": key.did, "pass": ok,
                                       "baseline_failed": True, "suite_sha256": j["bar"]["suite_sha256"], "tests_passed": 3, "tests_failed": 0,
                                       "reason": "x", "duration_ms": 1, "ts_ms": j["created_ms"] + 1}, key)
    return L, j, b, rc, verdict


def test_release_needs_trusted_verifier(tmp_path, ks):
    L, j, b, rc, verdict = _passed(tmp_path, ks)
    with pytest.raises(escrow.EscrowError, match="untrusted"):
        L.release(j["id"], b, rc, verdict(ks["other"]), now_ms=j["created_ms"] + 2)


def test_release_needs_pass_and_link(tmp_path, ks):
    L, j, b, rc, verdict = _passed(tmp_path, ks)
    with pytest.raises(escrow.EscrowError, match="not a pass"):
        L.release(j["id"], b, rc, verdict(ks["verifier"], ok=False), now_ms=j["created_ms"] + 2)
    with pytest.raises(escrow.EscrowError, match="link"):
        L.release(j["id"], b, rc, verdict(ks["verifier"], receipt="0" * 64), now_ms=j["created_ms"] + 2)


def test_release_only_pays_accepted_bid(tmp_path, ks):
    L, j, b, rc, verdict = _passed(tmp_path, ks)
    rival = Scripted(ks["other"], FIX, price="1").bid(j)
    with pytest.raises(escrow.EscrowError, match="accepted bid"):
        L.release(j["id"], rival, rc, verdict(ks["verifier"]), now_ms=j["created_ms"] + 2)


def test_double_settle_and_past_deadline(tmp_path, ks):
    L, j, b, rc, verdict = _passed(tmp_path, ks)
    with pytest.raises(escrow.EscrowError, match="deadline"):
        L.release(j["id"], b, rc, verdict(ks["verifier"]), now_ms=j["deadline_ms"] + 1)
    L.release(j["id"], b, rc, verdict(ks["verifier"]), now_ms=j["created_ms"] + 2)
    with pytest.raises(escrow.EscrowError, match="settled"):
        L.release(j["id"], b, rc, verdict(ks["verifier"]), now_ms=j["created_ms"] + 2)
    with pytest.raises(escrow.EscrowError, match="settled"):
        L.refund(j["id"], "x", now_ms=j["deadline_ms"] + 1)
    with pytest.raises(escrow.EscrowError, match="already locked"):
        L.lock(j)


def test_refund_before_deadline_needs_failing_verdict(tmp_path, ks):
    L, j, b, rc, verdict = _passed(tmp_path, ks)
    with pytest.raises(escrow.EscrowError, match="before deadline"):
        L.refund(j["id"], "changed my mind", now_ms=j["created_ms"] + 2)
    with pytest.raises(escrow.EscrowError, match="failing verdict"):
        L.refund(j["id"], "x", now_ms=j["created_ms"] + 2, verdict=verdict(ks["verifier"], ok=True))
    L.refund(j["id"], "late", now_ms=j["deadline_ms"] + 1)


def test_ledger_tamper_and_replay(tmp_path, ks):
    L = setup(tmp_path, ks)
    run(L, ks, FIX)
    run(L, ks, BAD)
    again = escrow.Ledger(tmp_path / "l.jsonl", {ks["verifier"].did})
    assert again.state.balances == L.state.balances
    lines = (tmp_path / "l.jsonl").read_text().splitlines()
    ev = json.loads(lines[0])
    ev["amount"] = "99999999"
    (tmp_path / "bad.jsonl").write_text("\n".join([json.dumps(ev)] + lines[1:]) + "\n")
    with pytest.raises(escrow.EscrowError, match="bad hash"):
        escrow.Ledger(tmp_path / "bad.jsonl", {ks["verifier"].did})
    (tmp_path / "drop.jsonl").write_text("\n".join(lines[:1] + lines[2:]) + "\n")
    with pytest.raises(escrow.EscrowError, match="broken chain"):
        escrow.Ledger(tmp_path / "drop.jsonl", {ks["verifier"].did})


def test_system_accounts_cannot_be_funded(tmp_path, ks):
    L = setup(tmp_path, ks)
    for acct in ("escrow:x", "treasury:proofroute", "faucet:USDC-sim"):
        with pytest.raises(escrow.EscrowError):
            L.fund(acct, "USDC-sim", 1, "x")
    with pytest.raises(escrow.EscrowError):
        L.fund(ks["poster"].did, "USD", 1, "real money is not an asset here")


def test_unknown_op_rejected(tmp_path, ks):
    L = setup(tmp_path, ks)
    with pytest.raises(escrow.EscrowError, match="unknown op"):
        L._append({"op": "mint", "account": "x"})


def test_conservation_random_sequences(tmp_path, ks):
    """I1 under a random mix of pass / fail / over-max jobs: balances always sum to 0 and nothing goes negative."""
    rnd = random.Random(7)
    L = setup(tmp_path, ks, credits=50_000_000)
    for _ in range(12):
        ans = rnd.choice([FIX, BAD])
        price = str(rnd.choice([1, 99, 100_000, 999_999, 1_000_000, 1_000_001]))
        run(L, ks, ans, price=price)
        assert L.state.total("USDC-sim") == 0
        assert all(v >= 0 for (a, _), v in L.state.balances.items() if not a.startswith("faucet:"))
    paid = L.state.bal(ks["provider"].did, "USDC-sim")
    fee = L.state.bal(escrow.TREASURY, "USDC-sim")
    assert L.state.bal(ks["poster"].did, "USDC-sim") == 50_000_000 - paid - fee
