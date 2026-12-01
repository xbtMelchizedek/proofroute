# proofroute

Pay for AI only when the result passes. Jobs, bids, a sandboxed verifier, an escrow ledger that releases on green, and a public **cost per passing fix** board built from signed receipts. Every model call is metered by [aimeter](https://github.com/xbtMelchizedek/aimeter).

Board: https://xbtmelchizedek.github.io/proofroute/ · Spec: [SPEC.md](SPEC.md) · GTM: [GTM.md](GTM.md)

## Real runs (Nov 30, 2026, 11:09–11:11 PM ET)

10 clean-room Python code-fix tasks × 3 open models, one attempt each, temperature 0, llama.cpp b12870 on one shared 8-vCPU box, no GPU. Source: [`data/runs/2026-11-30-local.jsonl`](data/runs/2026-11-30-local.jsonl) (30 jobs, 30/30 signatures and links valid).

| model (Q4_K_M) | passes | server CPU-s / pass | wall s / pass | FLOPs / pass (est) | median latency |
|---|---|---|---|---|---|
| Qwen2.5-Coder-3B-Instruct | 6/10 | 44.2 | 11.3 | 2.47e12 | 6,786 ms |
| Qwen2.5-Coder-1.5B-Instruct | 5/10 | 23.4 | 6.7 | 1.39e12 | 2,483 ms |
| Qwen2.5-Coder-0.5B-Instruct | 1/10 | 90.9 | 35.7 | 1.85e12 | 1,545 ms |

Per pass = summed over all attempts ÷ passes. FLOPs are estimates (2 × non-embedding params × tokens). Buyer cost was 0 for every run (self-hosted, price 0), so no USD is shown. n = 10: a small sample.

Not run yet: **FLOP testnet** (adapter built and tested against a fake CLI; the box testnet key holds 0.34 FLOP and offers need 0.9) and **OpenAI / Anthropic** (no paid API spend in v0).

## Install

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install "git+https://github.com/xbtMelchizedek/proofroute@v0.1.0"
proofroute --version
```

Verifier needs Linux + [bubblewrap](https://github.com/containers/bubblewrap) (`apt install bubblewrap`) and pytest.

## Use

```bash
# check every signature, link and verdict in a run log
proofroute verify-runs data/runs/2026-11-30-local.jsonl

# run the 10 tasks against your own OpenAI-compatible servers (llama.cpp, vLLM, Ollama)
proofroute bench --providers examples/providers.box.json --only local/qwen2.5-coder-1.5b \
  --out runs.jsonl --sim-credits 1000000     # USDC-sim: ledger credits, not money

# rebuild the board
proofroute board runs.jsonl -o web/data/board.json --label "your label"

# OpenAI-compatible gateway (127.0.0.1 only)
proofroute serve --providers examples/providers.box.json --port 8790
```

```python
from openai import OpenAI
c = OpenAI(base_url="http://127.0.0.1:8790/v1", api_key="x")
r = c.chat.completions.create(model="local/qwen2.5-coder-1.5b", messages=[{"role": "user", "content": "hi"}])
```

Jobs: `POST /v1/jobs` with `{"task": "<id from proofroute/codefix/>", "model": "local/qwen2.5-coder-1.5b"}`; the response carries the job, bid, receipt, verdict and ledger result. `GET /v1/board` returns the board JSON.

## Layout

| path | what |
|---|---|
| `proofroute/schema.py` | job, bid, receipt (embeds an aimeter record), verdict |
| `proofroute/escrow.py` | hash-chained ledger: fund, lock, accept, cancel, release, refund; invariants I1–I6 |
| `proofroute/verifier.py` | suite hash, static screen, baseline-must-fail, bubblewrap pytest run, junit count |
| `proofroute/market.py` | one job end to end |
| `proofroute/providers/` | `local_openai` (any OpenAI-compatible server), `flop_testnet` (official `flop` CLI, testnet only) |
| `proofroute/board.py`, `web/` | board builder and static page (Arc UI free core tokens) |
| `proofroute/codefix/` | 10 tasks: source, visible tests, hidden tests (public in v0, so "hidden" means hidden from the prompt only) |

## Tests

```bash
pip install -e ".[dev]" && pytest -q        # 45 tests (needs bubblewrap)
python3 scripts/secret_scan.py
```

## Not in v0

Real money, stablecoin settlement, mainnet, tokens. Streaming through the gateway. Non-code job types. Multi-verifier trust. On-chain pay-on-pass (FLOP channels pay the miner before our verifier runs; see [SPEC.md](SPEC.md#gaps-in-v0-stated-not-hidden)).

MIT. See [SECURITY.md](SECURITY.md) and [CONTRIBUTING.md](CONTRIBUTING.md).
