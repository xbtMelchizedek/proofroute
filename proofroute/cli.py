"""proofroute CLI: bench | board | serve | verify-runs."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from aimeter import keys as akeys
from aimeter.meter import Meter, Store

from . import __version__, board, escrow, keys, market, schema, tasks

HOME = Path(os.environ.get("PROOFROUTE_HOME", Path.home() / ".proofroute"))


def providers_from(cfg_path: Path, meter: Meter) -> dict:
    from .providers.flop_testnet import FlopTestnet
    from .providers.local_openai import LocalOpenAI
    out = {}
    for name, c in json.loads(Path(cfg_path).read_text()).items():
        k = keys.load_or_create(f"provider-{c['venue']}")
        if c["venue"] == "local":
            out[name] = LocalOpenAI(k, meter, c["base_url"], c["model"], c.get("pid_file"), c.get("label", "local-llama.cpp"))
        elif c["venue"] == "flop-testnet":
            out[name] = FlopTestnet(k, meter, c.get("model", "qwen/qwen3-14b"), c.get("max_escrow", "1.0"))
        else:
            raise ValueError(f"unknown venue {c['venue']!r}")
    return out


def _ctx(a):
    poster, ver = keys.load_or_create("poster"), keys.load_or_create("verifier")
    meter = Meter(akeys.load_or_create("meter"), Store(HOME / "meter.jsonl"))
    ledger = escrow.Ledger(HOME / "ledger.jsonl", {ver.did})
    return poster, ver, meter, ledger


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="proofroute")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bench", help="run every task against each configured model, one job each")
    b.add_argument("--providers", required=True)
    b.add_argument("--only", nargs="*", default=None, help="provider names")
    b.add_argument("--tasks", nargs="*", default=None)
    b.add_argument("--out", required=True, help="runs JSONL to append to")
    b.add_argument("--sim-credits", type=int, default=0, help="fund the poster with USDC-sim (ledger only, not money)")
    bo = sub.add_parser("board", help="build board.json from run logs")
    bo.add_argument("runs", nargs="+")
    bo.add_argument("-o", "--out", default="-")
    bo.add_argument("--label", default="real runs")
    bo.add_argument("--pending", nargs="*", default=[], help='"venue/model=status" for venues with no runs yet')
    s = sub.add_parser("serve", help="OpenAI-compatible gateway on 127.0.0.1")
    s.add_argument("--providers", required=True)
    s.add_argument("--port", type=int, default=8790)
    s.add_argument("--sim-credits", type=int, default=0)
    v = sub.add_parser("verify-runs", help="check every signature and link in run logs")
    v.add_argument("runs", nargs="+")
    a = ap.parse_args(argv)

    if a.cmd == "bench":
        poster, ver, meter, ledger = _ctx(a)
        if a.sim_credits:
            ledger.fund(poster.did, "USDC-sim", a.sim_credits, "sim credits for the bench; ledger only, not money")
        provs = providers_from(Path(a.providers), meter)
        names = a.only or list(provs)
        for t in tasks.all_tasks():
            if a.tasks and t["id"] not in a.tasks:
                continue
            for n in names:
                p = provs[n]
                price = {"asset": "FLOP-testnet", "amount": str(2 * 10**18)} if p.venue == "flop-testnet" else {"asset": "USDC-sim", "amount": "1000000"}
                if price["asset"] == "FLOP-testnet" and ledger.state.bal(poster.did, "FLOP-testnet") < escrow.lock_amount(int(price["amount"])):
                    ledger.fund(poster.did, "FLOP-testnet", escrow.lock_amount(int(price["amount"])), "ledger mirror of the box testnet wallet; testnet FLOP has no value")
                t0 = time.time()
                r = market.run_job(tasks.make_job(t, poster, price), t["hidden"], [p], ledger, ver, log=Path(a.out), task_id=t["id"])
                vd = r["verdict"] or {}
                print(json.dumps({"task": t["id"], "model": n, "pass": vd.get("pass"), "reason": vd.get("reason"), "settle": r["settle"]["op"], "s": round(time.time() - t0, 1)}), flush=True)
        return 0
    if a.cmd == "board":
        pend = [{"venue": x.split("=", 1)[0], "status": x.split("=", 1)[1]} for x in a.pending if "=" in x]
        out = json.dumps(board.build(board.load_runs([Path(p) for p in a.runs]), a.label, pend), indent=1)
        if a.out == "-":
            print(out)
        else:
            Path(a.out).write_text(out + "\n")
        return 0
    if a.cmd == "verify-runs":
        rows = board.load_runs([Path(p) for p in a.runs])
        bad = 0
        for i, r in enumerate(rows, 1):
            try:
                for k in ("job", "bid", "receipt", "verdict"):
                    if r.get(k):
                        schema.validate(k, r[k])
            except schema.SchemaError as e:
                bad += 1
                print(f"row {i}: {e}", file=sys.stderr)
        print(json.dumps({"rows": len(rows), "invalid": bad}))
        return 1 if bad else 0
    if a.cmd == "serve":
        from .gateway import Gateway, serve
        poster, ver, meter, ledger = _ctx(a)
        if a.sim_credits:
            ledger.fund(poster.did, "USDC-sim", a.sim_credits, "sim credits; ledger only, not money")
        gw = Gateway(providers_from(Path(a.providers), meter), ledger, poster, ver, HOME / "runs.jsonl", {"asset": "USDC-sim", "amount": "1000000"})
        print(f"proofroute gateway on http://127.0.0.1:{a.port}/v1", flush=True)
        serve(gw, a.port).serve_forever()
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
