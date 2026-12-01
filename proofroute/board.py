"""Price board: run logs -> board.json. Only real, verified runs count; every row links its receipts.

Columns per (task type, venue, model):
  attempts, passes, pass rate
  buyer cost per passing fix   = sum(price + fee) over passes / passes     (escrow pays only on pass)
  spend per passing fix        = sum(price actually paid on the rail, all attempts) / passes
  server CPU-s per passing fix = sum(meter.server_cpu_ms, all attempts) / passes   (self-hosted only)
  wall s per passing fix, median latency, tokens out per attempt
USD appears only when a receipt's meter record carries a USD figure. Units are never converted.
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from aimeter import export as meter_export

from . import escrow, schema


def _dec(v: Decimal, places: int = 6) -> str:
    q = v.quantize(Decimal(1).scaleb(-places)).normalize()
    return format(q, "f")


def load_runs(paths: list[Path]) -> list[dict]:
    rows = []
    for p in paths:
        for line in Path(p).read_text().splitlines():
            if line.strip():
                rows.append(json.loads(line) | {"_source": Path(p).name})
    return rows


def build(rows: list[dict], label: str, pending: list[dict] | None = None) -> dict:
    groups: dict[tuple, list] = defaultdict(list)
    rejected = 0
    for r in rows:
        if not (r.get("receipt") and r.get("verdict")):
            continue
        try:
            schema.validate("job", r["job"])
            schema.validate("bid", r["bid"])
            schema.validate("receipt", r["receipt"])
            schema.validate("verdict", r["verdict"])
        except schema.SchemaError:
            rejected += 1
            continue
        if r["verdict"]["receipt"] != r["receipt"]["id"] or r["receipt"]["job"] != r["job"]["id"]:
            rejected += 1
            continue
        groups[(r["job"]["type"], r["receipt"]["venue"], r["receipt"]["model"])].append(r)
    out = []
    for (tt, venue, model), rs in sorted(groups.items()):
        passes = [r for r in rs if r["verdict"]["pass"]]
        asset = rs[0]["receipt"]["cost"]["price"]["asset"]
        buyer = sum(Decimal(int(r["bid"]["price"]["amount"]) + escrow.fee_for(int(r["bid"]["price"]["amount"]))) for r in passes)
        rail = sum(Decimal(int(r["receipt"]["cost"]["price"]["amount"])) for r in rs)
        scale = Decimal(10) ** schema.ASSETS[asset]
        cpu = [int(r["receipt"]["meter"]["meta"]["server_cpu_ms"]) for r in rs if "server_cpu_ms" in r["receipt"]["meter"]["meta"]]
        lat = [r["receipt"]["meter"]["latency_ms"] for r in rs]
        tout = [r["receipt"]["meter"]["tokens"]["out"] for r in rs if r["receipt"]["meter"]["tokens"]["out"] is not None]
        usd = [Decimal(r["receipt"]["meter"]["cost"]["usd"]) for r in rs if r["receipt"]["meter"]["cost"]["usd"] is not None]
        n_pass = len(passes)
        out.append({
            "task_type": tt, "venue": venue, "model": model, "provider": rs[0]["receipt"]["meter"]["provider"],
            "attempts": len(rs), "passes": n_pass, "pass_rate": f"{n_pass}/{len(rs)}",
            "asset": asset, "cost_basis": rs[0]["receipt"]["cost"]["basis"],
            "buyer_cost_per_pass": _dec(buyer / scale / n_pass) if n_pass else None,
            "spend_per_pass": _dec(rail / scale / n_pass) if n_pass else None,
            "usd_per_pass": _dec(sum(usd) / n_pass, 9) if n_pass and len(usd) == len(rs) else None,
            "server_cpu_s_per_pass": _dec(Decimal(sum(cpu)) / 1000 / n_pass, 1) if n_pass and len(cpu) == len(rs) else None,
            "wall_s_per_pass": _dec(Decimal(sum(lat)) / 1000 / n_pass, 1) if n_pass else None,
            "median_latency_ms": int(statistics.median(lat)),
            "tokens_out_per_attempt": int(statistics.mean(tout)) if tout else None,
            "flops_per_pass_est": _dec(sum(Decimal(r["receipt"]["meter"]["compute"]["flops"]) for r in rs if r["receipt"]["meter"]["compute"]["flops"]) / n_pass, 0) if n_pass and all(r["receipt"]["meter"]["compute"]["flops"] for r in rs) else None,
            "tasks": sorted({(r["task_id"], r["verdict"]["pass"]) for r in rs}),
            "receipts": [{"task": r["task_id"], "pass": r["verdict"]["pass"], "reason": r["verdict"]["reason"], "receipt": r["receipt"]["id"],
                          "meter": r["receipt"]["meter"]["id"], "rail": r["receipt"]["rail"], "source": r["_source"]} for r in rs],
        })
    meters = [r["receipt"]["meter"] for r in rows if r.get("receipt")]
    grades = [{"record": r["receipt"]["meter"]["id"], "task_type": r["job"]["type"], "pass": r["verdict"]["pass"]} for r in rows if r.get("verdict")]
    return {"v": "proofroute.board/0", "label": label, "rows": out, "runs_rejected": rejected, "pending": pending or [],
            "meter_index": meter_export.build_index(meters, grades, source="proofroute runs")}
