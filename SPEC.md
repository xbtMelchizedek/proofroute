# proofroute v0 — spec (one page)

**Pay only for results that pass.** A buyer posts a job with a machine-checkable bar and a max price. Providers bid. The winner returns a result and a signed receipt. A verifier runs the bar. Escrow releases on a pass and refunds on a fail. Receipts feed a public price-per-verified-result board. No new chain; v0 escrow is a local ledger, stablecoin settlement later.

## Objects (JSON, canonical, ed25519 did:key, domain-separated hashes)

| object | signed by | key fields |
|---|---|---|
| **job** `proofroute.job/0` | poster | `type` (`code-fix/python-pytest`), `task` {instructions, target, files, visible_tests}, `bar` {`pytest-all-pass`, `suite_sha256` (visible + hidden tests), `baseline_must_fail`, `timeout_s`}, `max_price` {asset, amount}, `deadline_ms`, `nonce` |
| **bid** `proofroute.bid/0` | provider | `job`, `venue` (`local` · `flop-testnet` · `openai-compatible`), `model`, `price`, `expires_ms` |
| **receipt** `proofroute.receipt/0` | provider | `job`, `bid`, `model`, `result_sha256`, **`meter`** (a full [aimeter](https://github.com/xbtMelchizedek/aimeter) record: tokens, bytes, latency, FLOPs est, USD, signed by the gateway's meter), `cost` {price, basis}, `rail` (`local` · `flop-testnet-channel` {channel, settle_tx, miner, verified_turns} · `none`) |
| **verdict** `proofroute.verdict/0` | verifier | `job`, `receipt`, `pass`, `baseline_failed`, `suite_sha256`, `tests_passed`, `tests_failed`, `reason` |

`id = sha256(TAG ‖ canonical(object − id − sig))`, `sig = ed25519(TAG ‖ canonical(object − sig))`, TAG per type. Amounts are integer base-unit strings. Assets v0: `USDC-sim` (6 dp, ledger credits, not money) and `FLOP-testnet` (18 dp, no value). Unknown fields fail validation.

## Flow

| # | step | fails closed when |
|---|---|---|
| 1 | poster signs job; ledger **locks** `max_price × 1.05` | poster balance short |
| 2 | providers bid; cheapest valid bid ≤ max is **accepted** (one winner) | no bid → **cancel**, full refund |
| 3 | provider runs; gateway meters the call (aimeter record) | provider error → no receipt, refund at deadline |
| 4 | provider signs receipt embedding the meter record | meter record invalid, model mismatch |
| 5 | verifier: suite hash check → static screen → baseline run (must fail) → candidate run in bubblewrap (no network, ro root, timeout, 1 GB AS) → pass = every defined test passed, 0 failed/errored/skipped (junit) | any mismatch = fail |
| 6 | pass → **release**: price to provider, 5% fee to treasury, rest to poster. fail → **refund** all | untrusted verifier, link mismatch, past deadline, double settle |

## Ledger invariants (each has a test)

I1 every asset sums to 0 · I2 lock once, settle once · I3 release needs a trusted pass verdict over this job's receipt for the accepted bid, price ≤ max · I4 release ≤ lock, fee = ⌈price × 5%⌉ · I5 hash-chained lines; tamper or drop fails the load · I6 one accepted bid; cancel only before accept.

## Fee model

| item | v0 |
|---|---|
| take rate | **5% of escrowed spend that is released** (charged to the buyer on top of the bid, only on a pass) |
| fail | buyer pays 0; provider eats its compute |
| verification | included; measured 0.37 s median, 0.69 s max wall per job on the box (30 real jobs) |
| comparison | OpenRouter: 5.5% on card credit purchases, 5% crypto, 8% Business ([pricing](https://openrouter.ai/pricing)), charged whether or not the answer works |

## Gaps in v0 (stated, not hidden)

| gap | effect | next |
|---|---|---|
| FLOP channels pay the miner on cooperative close, before our verifier runs | pay-on-pass holds only in our ledger, not on chain | conditional close / escrow contract keyed to a verdict |
| tokens are provider-reported | a receipt proves the meter, not the provider | TEE quotes, provider-signed usage |
| candidate runs in the same interpreter as pytest | a hostile file could try to fake a green run; v0 has a static deny list + junit count check | run tests in a separate process from the candidate import |
| single verifier key | trust is one operator | k-of-n verifiers, verifier staking |
| v0 hidden tests are public in this repo | a provider could train on them; they are hidden from the prompt only | buyer-held hidden suites (only `suite_sha256` is public) |
| one job type | only test-checkable code fixes | Extract-A/B ([aimeter GRADES](https://github.com/xbtMelchizedek/aimeter/blob/main/GRADES.md)) |
