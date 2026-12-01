"""FLOP testnet miners via the official `flop session run` CLI and the box's testnet-only key.

Discovery reads third-party offer indexes (untrusted; the CLI re-verifies the miner-signed offer on chain).
Escrow is the offer's minEscrow. Cooperative close pays the miner all of it, before our verifier runs:
v0 cannot hold FLOP until a pass (see SPEC.md "gaps"). The password is read from a file into the child's
environment and never printed; the keystore path comes from the environment, never from the repo.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

from aimeter.meter import Meter

from .base import Completion, Provider

INDEXERS = [u.strip().rstrip("/") for u in os.environ.get("FLOP_INDEXERS", "https://flop.tensormesh.app,https://flopmesh.com").split(",") if u.strip()]
ENDPOINT_RE = re.compile(r"^https://[a-z0-9.-]+/?$")
SS58_RE = re.compile(r"^5[1-9A-HJ-NP-Za-km-z]{46,47}$")


def _get(url: str) -> dict:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"accept": "application/json"}), timeout=15) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return {}


def discover(model: str, max_escrow: Decimal) -> list[dict]:
    """Ready miners serving `model` with a live signed offer whose minEscrow <= max_escrow, cheapest first."""
    out, seen = [], set()
    for idx in INDEXERS:
        miners = _get(f"{idx}/api/miners").get("data") or []
        offers = _get(f"{idx}/api/session-offers?limit=100").get("data") or []
        best: dict[str, Decimal] = {}
        for o in offers:
            of = o.get("offer", o)
            try:
                me = Decimal(int(of.get("minEscrow", "0"))) / Decimal(10**18)
            except (TypeError, ValueError):
                continue
            if of.get("miner") and (of["miner"] not in best or me < best[of["miner"]]):
                best[of["miner"]] = me
        for m in miners:
            mid, ep = m.get("miner"), str(m.get("endpoint", ""))
            if not (m.get("ready") and mid in best and mid not in seen and SS58_RE.match(str(mid)) and ENDPOINT_RE.match(ep)):
                continue
            # Escrow = max(signed offer minEscrow, the directory's listed minimum), as route_spend does:
            # some offers sign a dust minimum the miner will not actually serve.
            try:
                listed = Decimal(str(m.get("minEscrowFlop"))) if m.get("minEscrowFlop") is not None else Decimal(0)
            except ArithmeticError:
                continue
            need = max(best[mid], listed)
            if str(m.get("model", "")).lower() != model or need > max_escrow:
                continue
            seen.add(mid)
            out.append({"miner": mid, "endpoint": ep.rstrip("/"), "min_escrow": need, "indexer": idx,
                        "load": int(m.get("in_progress") or 0) + int(m.get("waiting") or 0)})
    return sorted(out, key=lambda c: (c["min_escrow"], c["load"]))


class FlopTestnet(Provider):
    venue = "flop-testnet"

    def __init__(self, key, meter: Meter, model: str = "qwen/qwen3-14b", max_escrow: str = "1.0", cli: str | None = None,
                 secrets_dir: str | None = None, timeout_s: int = 2400):
        super().__init__(key)
        self.meter, self.model, self.max_escrow = meter, model, Decimal(max_escrow)
        self.cli = cli or os.environ.get("FLOP_CLI", "")
        self.secrets = Path(secrets_dir or os.environ.get("FLOP_TESTNET_SECRETS", ""))
        self.timeout_s, self._pick, self.declined = timeout_s, None, None

    FEE_PAD = Decimal("0.05")  # open + settle fees kept on top of the escrow

    def free_balance(self) -> Decimal | None:
        """Free testnet FLOP of the box key, via the official CLI (read-only). None if unreadable."""
        try:
            addr = (self.secrets / "address").read_text().strip()
            p = subprocess.run(["node", self.cli, "--network", "testnet", "balance", addr, "--json"], capture_output=True, text=True, timeout=90)
            j = json.loads(p.stdout[p.stdout.find("{"): p.stdout.rfind("}") + 1])
            return Decimal(int(j["free"])) / Decimal(10**18)
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
            return None

    def price_for(self, job):
        if job["max_price"]["asset"] != "FLOP-testnet":
            return None
        cands = discover(self.model, self.max_escrow)
        if not cands:
            return None
        free = self.free_balance()
        if free is None or free < cands[0]["min_escrow"] + self.FEE_PAD:
            self.declined = f"free testnet balance {free} < escrow {cands[0]['min_escrow']} + fees"
            return None  # decline rather than open a channel we cannot fund
        self._pick = cands[0]
        wei = int(self._pick["min_escrow"] * 10**18)
        return {"asset": "FLOP-testnet", "amount": str(wei)}

    def complete(self, prompt: str, max_tokens: int, asset: str = "FLOP-testnet") -> Completion:
        pick = self._pick or (discover(self.model, self.max_escrow) or [None])[0]
        if pick is None:
            raise RuntimeError("no ready FLOP testnet miner with a live offer within max_escrow")
        if not (self.cli and Path(self.cli).is_file() and (self.secrets / "agent.keystore.json").is_file()):
            raise RuntimeError("FLOP_CLI and FLOP_TESTNET_SECRETS must point at the CLI and the testnet-only keystore")
        escrow = format(pick["min_escrow"].normalize(), "f")
        env = {**os.environ, "FLOP_PW": (self.secrets / "agent.pass").read_text().strip(), "FLOP_INDEXER_URL": pick["indexer"]}
        cmd = ["node", self.cli, "--network", "testnet", "--keystore", str(self.secrets / "agent.keystore.json"), "--password-env", "FLOP_PW",
               "session", "run", "--miner", pick["miner"], "--endpoint", pick["endpoint"], "--model", self.model,
               "--max-flop", escrow, "--max-duration", "1200", "--max-tokens", str(max_tokens), "--via", "offer", "--prompt", prompt, "--json"]
        t0 = time.monotonic()
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout_s, env=env)
            out = p.stdout
        except subprocess.TimeoutExpired as e:
            out = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        lat = int((time.monotonic() - t0) * 1000)
        res = {}
        st = out.rfind("\n{")
        try:
            res = json.loads(out[st + 1 if st >= 0 else out.find("{"): out.rfind("}") + 1])
        except ValueError:
            res = {}
        ok = bool(res.get("channel") and res.get("settle_tx") and int(res.get("verified_turns") or 0) > 0 and not res.get("code"))
        public = {k: res.get(k) for k in ("reply", "miner", "channel", "settle_tx", "cooperative", "verified_turns", "finish_reason", "completion_tokens") if k in res}
        ct = res.get("completion_tokens")
        tokens_out = int(ct) if isinstance(ct, (int, str)) and str(ct).isdigit() else None
        rec = self.meter.record(provider="flop-testnet", provider_kind="native", kind="flop.session",
                                request_bytes=prompt.encode(), response_bytes=json.dumps(public, sort_keys=True).encode(),
                                status=200 if ok else 0, latency_ms=lat, ttfb_ms=None, stream=False, model_hint=self.model,
                                tokens=(None, tokens_out), native={"asset": "FLOP-testnet", "amount": escrow} if res.get("channel") else None,
                                meta={"miner": pick["miner"], "endpoint": pick["endpoint"], "indexer": pick["indexer"],
                                      "channel": str(res.get("channel", "")), "settle_tx": str(res.get("settle_tx", ""))})
        rail = {"kind": "flop-testnet-channel", "channel": res["channel"], "settle_tx": res["settle_tx"], "miner": pick["miner"],
                "verified_turns": int(res["verified_turns"])} if ok else {"kind": "none"}
        wei = str(int(Decimal(escrow) * 10**18)) if res.get("channel") else "0"
        return Completion(str(res.get("reply") or ""), rec, rail, {"asset": "FLOP-testnet", "amount": wei}, "flop-channel-escrow")
