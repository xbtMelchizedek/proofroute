"""One job end to end: lock -> bids -> run -> receipt -> verify -> release or refund.

The provider never touches the escrow; the ledger enforces pay-on-pass (escrow.py I3).
Bench mode passes one provider so every model is measured on every task.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import canon, escrow, keys, schema, tasks, verifier
from .providers.base import Provider


def run_job(job: dict, hidden: dict, providers: list[Provider], ledger: escrow.Ledger, verifier_key: keys.SigningKey,
            max_tokens: int = 700, allow_unsandboxed: bool = False, log: Path | None = None, task_id: str = "") -> dict:
    schema.validate("job", job)
    lock = ledger.lock(job)
    now = int(time.time() * 1000)
    bids = []
    for p in providers:
        try:
            b = p.bid(job)
        except Exception as e:  # one bad provider must not sink the job
            b = None
            print(f"bid failed for {p.venue}/{p.model}: {type(e).__name__}")
        if b and int(b["price"]["amount"]) <= int(job["max_price"]["amount"]) and b["price"]["asset"] == job["max_price"]["asset"] and b["expires_ms"] > now:
            bids.append((b, p))
    if not bids:
        st = ledger.cancel(job["id"], "no bids")
        return _out(job, None, None, None, st, task_id, log, lock)
    bids.sort(key=lambda bp: int(bp[0]["price"]["amount"]))
    bid, prov = bids[0]
    ledger.accept(job["id"], bid)
    comp = prov.complete(tasks.prompt_for(job), max_tokens, asset=job["max_price"]["asset"])
    candidate = tasks.extract_code(comp.text)
    receipt = schema.sign("receipt", {
        "v": "proofroute.receipt/0", "job": job["id"], "bid": bid["id"], "provider": prov.key.did, "venue": prov.venue,
        "model": comp.meter["model"], "result_sha256": canon.digest("result", {"target": job["task"]["target"], "text": candidate}),
        "meter": comp.meter, "cost": {"price": comp.price, "basis": comp.basis}, "rail": comp.rail, "ts_ms": int(time.time() * 1000),
    }, prov.key)
    v = verifier.check(job, hidden, candidate, allow_unsandboxed=allow_unsandboxed)
    verdict = schema.sign("verdict", {
        "v": "proofroute.verdict/0", "job": job["id"], "receipt": receipt["id"], "verifier": verifier_key.did,
        "suite_sha256": job["bar"]["suite_sha256"], "ts_ms": int(time.time() * 1000), **v,
    }, verifier_key)
    now = int(time.time() * 1000)
    if verdict["pass"]:
        st = ledger.release(job["id"], bid, receipt, verdict, now_ms=now)
    else:
        st = ledger.refund(job["id"], f"verdict fail: {verdict['reason']}", now_ms=now, verdict=verdict)
    return _out(job, bid, receipt, verdict, st, task_id, log, lock, candidate)


def _out(job, bid, receipt, verdict, settle, task_id, log, lock, candidate=None):
    row = {"task_id": task_id, "job": job, "bid": bid, "receipt": receipt, "verdict": verdict,
           "lock_hash": lock["hash"], "settle": {"op": settle["op"], "hash": settle["hash"]}, "candidate": candidate}
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")
    return row
