"""Escrow ledger v0: a local, hash-chained, append-only JSONL file. Not a chain, not money.

Invariants (each has a test):
  I1 conservation: for every asset, the sum of all balances is 0. Only `faucet:` accounts may go negative.
  I2 one settlement: a job is locked once and then released or refunded once, never both.
  I3 pay on pass only: release needs a valid pass verdict from a trusted verifier, for this job,
     over a receipt whose bid is for this job, from the same provider, priced <= max_price.
  I4 bounded: a release moves at most what was locked; the fee is 5% of the price, rounded up.
  I5 tamper evident: every line carries the hash of the previous line; a bad link fails the load.
  I6 one winner: a job accepts one bid; release pays only that bid. A poster may cancel only before accepting.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from . import canon, schema

FEE_BPS = 500  # 5% of escrowed spend that is released to a provider
TREASURY = "treasury:proofroute"
GENESIS = "0" * 64
OPS = {"fund", "lock", "accept", "cancel", "release", "refund"}


class EscrowError(ValueError):
    pass


def fee_for(price: int) -> int:
    # Rounds up so the fee is never 0 on a paid job.
    return -(-price * FEE_BPS // 10_000)


def lock_amount(max_price: int) -> int:
    return max_price + fee_for(max_price)


@dataclass
class State:
    balances: dict[tuple[str, str], int] = field(default_factory=dict)
    jobs: dict[str, dict] = field(default_factory=dict)  # job id -> {status, asset, locked, poster, deadline_ms, max}

    def bal(self, acct: str, asset: str) -> int:
        return self.balances.get((acct, asset), 0)

    def move(self, src: str, dst: str, asset: str, amt: int) -> None:
        if amt < 0:
            raise EscrowError("negative move")
        if amt == 0:
            return
        if not src.startswith("faucet:") and self.bal(src, asset) < amt:
            raise EscrowError(f"insufficient {asset} in {src}: {self.bal(src, asset)} < {amt}")
        self.balances[(src, asset)] = self.bal(src, asset) - amt
        self.balances[(dst, asset)] = self.bal(dst, asset) + amt

    def total(self, asset: str) -> int:
        return sum(v for (a, s), v in self.balances.items() if s == asset)


class Ledger:
    def __init__(self, path: Path, trusted_verifiers: set[str]):
        self.path = Path(path)
        self.trusted = set(trusted_verifiers)
        self.lines: list[dict] = []
        self.state = State()
        if self.path.exists():
            for raw in self.path.read_text().splitlines():
                if raw.strip():
                    self._apply(json.loads(raw), replay=True)

    @property
    def head(self) -> str:
        return self.lines[-1]["hash"] if self.lines else GENESIS

    # ---- public ops ------------------------------------------------------
    def fund(self, account: str, asset: str, amount: int, note: str) -> dict:
        """Sim credits only. FLOP-testnet funding mirrors a real testnet wallet; note says which."""
        return self._append({"op": "fund", "account": account, "asset": asset, "amount": str(amount), "note": note})

    def lock(self, job: dict) -> dict:
        schema.validate("job", job)
        return self._append({"op": "lock", "job": job})

    def accept(self, job_id: str, bid: dict) -> dict:
        return self._append({"op": "accept", "job_id": job_id, "bid": bid})

    def cancel(self, job_id: str, reason: str) -> dict:
        return self._append({"op": "cancel", "job_id": job_id, "reason": reason})

    def release(self, job_id: str, bid: dict, receipt: dict, verdict: dict, now_ms: int) -> dict:
        return self._append({"op": "release", "job_id": job_id, "bid": bid, "receipt": receipt, "verdict": verdict, "now_ms": now_ms})

    def refund(self, job_id: str, reason: str, now_ms: int, verdict: dict | None = None) -> dict:
        return self._append({"op": "refund", "job_id": job_id, "reason": reason, "now_ms": now_ms, "verdict": verdict})

    # ---- core ------------------------------------------------------------
    def _append(self, ev: dict) -> dict:
        line = dict(ev, prev=self.head)
        line["hash"] = canon.digest("ledger", line)
        self._apply(line, replay=False)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a") as f:
            f.write(canon.canonical(line) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return line

    def _apply(self, line: dict, replay: bool) -> None:
        if line.get("prev") != self.head:
            raise EscrowError(f"broken chain at line {len(self.lines) + 1}")
        body = {k: v for k, v in line.items() if k != "hash"}
        if canon.digest("ledger", body) != line.get("hash"):
            raise EscrowError(f"bad hash at line {len(self.lines) + 1}")
        # Apply on a copy so a failed op leaves state untouched.
        st = State(dict(self.state.balances), {k: dict(v) for k, v in self.state.jobs.items()})
        fn = getattr(self, "_op_" + str(line.get("op")), None) if line.get("op") in OPS else None
        if fn is None:
            raise EscrowError(f"unknown op {line.get('op')!r}")
        fn(st, line)
        for asset in schema.ASSETS:
            if st.total(asset) != 0:
                raise EscrowError(f"I1 conservation broken for {asset}")
        self.state = st
        self.lines.append(line)

    def _op_fund(self, st: State, ev: dict) -> None:
        if ev["asset"] not in schema.ASSETS or not schema.AMOUNT_RE.fullmatch(ev["amount"]):
            raise EscrowError("bad fund")
        if ev["account"].startswith(("escrow:", "faucet:", "treasury:")):
            raise EscrowError("cannot fund a system account")
        st.move(f"faucet:{ev['asset']}", ev["account"], ev["asset"], int(ev["amount"]))

    def _op_lock(self, st: State, ev: dict) -> None:
        job = ev["job"]
        schema.validate("job", job)
        if job["id"] in st.jobs:
            raise EscrowError("I2 job already locked")
        asset, mx = job["max_price"]["asset"], int(job["max_price"]["amount"])
        amt = lock_amount(mx)
        st.move(job["poster"], f"escrow:{job['id']}", asset, amt)
        st.jobs[job["id"]] = {"status": "locked", "asset": asset, "locked": amt, "max": mx,
                              "poster": job["poster"], "deadline_ms": job["deadline_ms"]}

    def _settled(self, st: State, job_id: str, want: str = "accepted") -> dict:
        j = st.jobs.get(job_id)
        if j is None:
            raise EscrowError("unknown job")
        if j["status"] in ("released", "refunded", "cancelled"):
            raise EscrowError("I2 job already settled")
        if j["status"] != want:
            raise EscrowError(f"job is {j['status']}, expected {want}")
        return j

    def _op_accept(self, st: State, ev: dict) -> None:
        j = self._settled(st, ev["job_id"], want="locked")
        bid = schema.validate("bid", ev["bid"])
        if bid["job"] != ev["job_id"] or bid["price"]["asset"] != j["asset"] or int(bid["price"]["amount"]) > j["max"]:
            raise EscrowError("I6 bid does not fit this job")
        j.update(status="accepted", bid=bid["id"])

    def _op_cancel(self, st: State, ev: dict) -> None:
        j = self._settled(st, ev["job_id"], want="locked")
        esc = f"escrow:{ev['job_id']}"
        st.move(esc, j["poster"], j["asset"], st.bal(esc, j["asset"]))
        j.update(status="cancelled")

    def _op_release(self, st: State, ev: dict) -> None:
        jid = ev["job_id"]
        j = self._settled(st, jid)
        bid = schema.validate("bid", ev["bid"])
        rc = schema.validate("receipt", ev["receipt"])
        vd = schema.validate("verdict", ev["verdict"])
        if vd["verifier"] not in self.trusted:
            raise EscrowError("I3 untrusted verifier")
        if not vd["pass"]:
            raise EscrowError("I3 verdict is not a pass")
        if not (vd["job"] == rc["job"] == bid["job"] == jid):
            raise EscrowError("I3 job mismatch")
        if bid["id"] != j["bid"]:
            raise EscrowError("I6 release must pay the accepted bid")
        if vd["receipt"] != rc["id"] or rc["bid"] != bid["id"] or rc["provider"] != bid["provider"]:
            raise EscrowError("I3 receipt/bid link mismatch")
        if bid["price"]["asset"] != j["asset"]:
            raise EscrowError("I3 asset mismatch")
        price = int(bid["price"]["amount"])
        if price > j["max"]:
            raise EscrowError("I3 bid above max_price")
        if vd["ts_ms"] > j["deadline_ms"] or ev["now_ms"] > j["deadline_ms"]:
            raise EscrowError("I3 past deadline, refund instead")
        fee = fee_for(price)
        esc = f"escrow:{jid}"
        if price + fee > j["locked"]:
            raise EscrowError("I4 release exceeds lock")
        st.move(esc, bid["provider"], j["asset"], price)
        st.move(esc, TREASURY, j["asset"], fee)
        st.move(esc, j["poster"], j["asset"], st.bal(esc, j["asset"]))
        j.update(status="released", provider=bid["provider"], price=price, fee=fee)

    def _op_refund(self, st: State, ev: dict) -> None:
        jid = ev["job_id"]
        j = st.jobs.get(jid)
        if j is None or j["status"] not in ("locked", "accepted"):
            raise EscrowError("I2 job already settled or unknown")
        vd = ev.get("verdict")
        if vd is not None:
            schema.validate("verdict", vd)
            if j["status"] != "accepted":
                raise EscrowError("a verdict refund needs an accepted bid")
            if vd["job"] != jid or vd["verifier"] not in self.trusted:
                raise EscrowError("refund verdict mismatch")
            if vd["pass"]:
                raise EscrowError("refund needs a failing verdict or an expired deadline")
        elif ev["now_ms"] <= j["deadline_ms"]:
            raise EscrowError("refund before deadline needs a failing verdict")
        esc = f"escrow:{jid}"
        st.move(esc, j["poster"], j["asset"], st.bal(esc, j["asset"]))
        j.update(status="refunded")
