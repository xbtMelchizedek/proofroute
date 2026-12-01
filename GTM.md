# proofroute — go-to-market note (draft, internal)

**One line:** OpenRouter-style routing where you pay only for results that pass your tests, with a free public board of cost per verified result.

## Numbers first (real, from this repo)

| measure | value | source |
|---|---|---|
| jobs run | 30 (10 code-fix tasks × 3 open models) | `data/runs/2026-11-30-local.jsonl`, 30/30 signatures valid |
| pass rate | Qwen2.5-Coder 3B 6/10 · 1.5B 5/10 · 0.5B 1/10 | board |
| server CPU-s per passing fix | 1.5B 23.4 · 3B 44.2 · 0.5B 90.9 | aimeter `server_cpu_ms`, all attempts ÷ passes |
| verifier cost | 0.37 s median, 0.69 s max wall per job | verdict `duration_ms` |
| what a failed attempt cost the buyer | 0 | escrow refunds |

n = 10 per model on one shared CPU box. It proves the loop, not a leaderboard.

## First customers

| segment | why they pay | first offer |
|---|---|---|
| agent / coding-tool teams (CI bots, PR fixers, eval teams) | they already have tests; they pay for tokens that produce red builds | gateway drop-in (`base_url`), pay-on-green |
| teams running many cheap open models | need to know which model is cheapest *per passing fix*, not per token | free board + private board on their own suite |
| providers (open-model hosts, FLOP miners, Pearl GPUs, TAO subnets) | a demand channel that rewards quality, not just price | list on the board, bid on jobs |

## Distribution

| channel | cost to us | what it does |
|---|---|---|
| free public price board ("cost per passing fix") | CI minutes + our own runs | the thing people link to; every row links its receipts |
| 20 design partners on free credits | assumption: $100/partner/month × 3 months = **$6,000** total | real suites, real failure cases, testimonials |
| framework plugins: OpenAI SDK base_url, LangGraph, CrewAI, Aider/OpenHands/SWE-agent runners, GitHub Action | dev time | job submission from where the tests already run |
| aimeter (MIT) as the standard per-call record | dev time | every metered call is a future board row |

## Breakeven (assumptions labeled; only the 5% is our design)

Revenue = 5% × released escrow (GMV). Breakeven GMV = monthly opex ÷ 0.05.

| monthly opex (assumption) | breakeven GMV / month | devs at $50 / mo | devs at $200 / mo | devs at $1,000 / mo |
|---|---|---|---|---|
| $8k (1 builder + infra) | $160k | 3,200 | 800 | 160 |
| $25k (2 people + infra) | $500k | 10,000 | 2,500 | 500 |
| $60k (small team) | $1.2M | 24,000 | 6,000 | 1,200 |

"$ / mo" = released spend per paying dev, an assumption to be replaced by design-partner data. Verification is not the cost driver: 0.37 s median wall per job, against 1.5–6.8 s median model latency in the same runs.

## Kill criterion

| day | gate | if missed |
|---|---|---|
| 30 | 20 design partners onboarded, ≥ 5 running jobs weekly | narrow to one framework plugin |
| 60 | board cited by ≥ 3 outside sources; ≥ 2 non-box providers bidding | stop provider work, sell metering only |
| **90** | **≥ 100 paying devs** (paid ≥ 1 released job) | **kill the marketplace**; keep aimeter + board as open source |

100 paying devs at $200/mo is $1k/mo revenue: a demand signal, not breakeven (800–2,500 devs, table above).

## The honest case against

| risk | why it may kill this |
|---|---|
| **incumbents** | OpenRouter already routes most open/closed models at 5.5% / 5% crypto / 8% Business on credit purchases ([pricing](https://openrouter.ai/pricing)); Martian and Not Diamond sell model routing; LiteLLM, Portkey and Helicone own the proxy/observability slot. Any of them can add "retry until tests pass" as a feature. |
| **verification is only cheap for test-checkable tasks** | code with tests, schema extraction, math with answers. Most paid AI work (writing, research, design) has no cheap bar, so the market is a slice. |
| **receipts are self-reported** | tokens and models come from the provider; our signature proves our meter, not their honesty. A provider can claim a 70B model and serve an 8B one. Needs TEE quotes or spot-check re-runs. |
| **providers carry fail risk** | pay-on-pass shifts the cost of failure to providers. Rational providers will price it in, so "cheaper" may become "same price, fewer tokens". |
| **Goodhart** | if the bar is the visible tests, providers overfit. Hidden tests help; leaked suites do not. |
| **running untrusted code** | the verifier executes model output. One sandbox escape is a breach. |
| **buyers must write the bar** | teams without good tests cannot use it; writing tests is the hard part. |
| **settlement** | stablecoin escrow is money transmission territory in many places; v0 avoids it with a local ledger. FLOP testnet has no value, and its channels pay before verification. |

## What we do not do

No token. No new chain. No outreach until palmer says so. Drafts only.
