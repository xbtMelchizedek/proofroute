import json
import threading
import urllib.request
from decimal import Decimal
from pathlib import Path

import pytest

from aimeter import keys as akeys
from aimeter.meter import Meter

from proofroute import board, escrow, market, tasks
from proofroute.gateway import Gateway, serve
from proofroute.providers import flop_testnet
from tests.conftest import Scripted

T = {t["id"]: t for t in tasks.all_tasks()}
FIX = "def sum_to(n):\n    return n * (n + 1) // 2 if n > 0 else 0\n"


def test_board_counts_only_verified_and_divides_by_passes(tmp_path, ks):
    L = escrow.Ledger(tmp_path / "l.jsonl", {ks["verifier"].did})
    L.fund(ks["poster"].did, "USDC-sim", 10**9, "test")
    log = tmp_path / "runs.jsonl"
    for ans in (FIX, "def sum_to(n):\n    return 0\n", FIX):
        j = tasks.make_job(T["off_by_one_range"], ks["poster"], {"asset": "USDC-sim", "amount": "1000000"})
        market.run_job(j, T["off_by_one_range"]["hidden"], [Scripted(ks["provider"], ans, price="200000")], L, ks["verifier"], log=log, task_id="off_by_one_range")
    rows = board.load_runs([log])
    rows.append(json.loads(json.dumps(rows[0])) | {"_source": "forged"})
    rows[-1]["receipt"]["cost"]["price"]["amount"] = "1"
    b = board.build(rows, "test", [{"venue": "x", "status": "y"}])
    [r] = b["rows"]
    assert (r["attempts"], r["passes"], r["pass_rate"]) == (3, 2, "2/3")
    assert r["buyer_cost_per_pass"] == "0.21"  # (0.2 + 5% fee), only on passes
    assert b["runs_rejected"] == 1 and b["pending"] == [{"venue": "x", "status": "y"}]
    assert b["meter_index"]["records_verified"] == 4  # forged row's meter record is itself still valid


@pytest.fixture
def gw(tmp_path, ks):
    L = escrow.Ledger(tmp_path / "l.jsonl", {ks["verifier"].did})
    L.fund(ks["poster"].did, "USDC-sim", 10**9, "test")
    g = Gateway({"mock/fixer": Scripted(ks["provider"], FIX, price="0")}, L, ks["poster"], ks["verifier"], tmp_path / "runs.jsonl", {"asset": "USDC-sim", "amount": "1000000"})
    srv = serve(g, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def _post(url, body, headers=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_openai_sdk_against_gateway(gw):
    openai = pytest.importorskip("openai")
    c = openai.OpenAI(base_url=f"{gw}/v1", api_key="x")
    assert [m.id for m in c.models.list().data] == ["mock/fixer"]
    r = c.chat.completions.create(model="mock/fixer", messages=[{"role": "user", "content": "fix it"}])
    assert r.choices[0].message.content == FIX and r.usage.completion_tokens == 5
    assert r.model_extra["proofroute"]["meter"]["v"] == "aimeter.record/0"


def test_gateway_job_and_board(gw):
    code, out = _post(f"{gw}/v1/jobs", {"task": "off_by_one_range", "model": "mock/fixer"})
    assert code == 200 and out["verdict"]["pass"] and out["settle"]["op"] == "release"
    with urllib.request.urlopen(f"{gw}/v1/board") as r:
        assert json.loads(r.read())["rows"][0]["passes"] == 1


def test_gateway_refusals(gw):
    assert _post(f"{gw}/v1/chat/completions", {"model": "nope"})[0] == 404
    assert _post(f"{gw}/v1/chat/completions", {"model": "mock/fixer", "stream": True})[0] == 400
    assert _post(f"{gw}/v1/chat/completions", {"model": "mock/fixer"}, {"origin": "https://x.example"})[0] == 403
    assert _post(f"{gw}/v1/jobs", {"task": "nope", "model": "mock/fixer"})[0] == 404


FAKE_CLI = r"""
const a = process.argv.slice(2);
if (a.includes('balance')) { console.log(JSON.stringify({ free: process.env.FAKE_FREE ?? '5000000000000000000' })); process.exit(0); }
if (!process.env.FLOP_PW) { console.log('{"code":"NO_PW"}'); process.exit(1); }
console.log('2026 RPC-CORE: noise');
console.log(JSON.stringify({ reply: '```python\ndef sum_to(n):\n    return n * (n + 1) // 2 if n > 0 else 0\n```', miner: a[a.indexOf('--miner') + 1],
  channel: '0x' + 'ab'.repeat(32), settle_tx: '0x' + 'cd'.repeat(32), cooperative: true, verified_turns: 1, finish_reason: 'stop', completion_tokens: '33' }, null, 1));
"""


@pytest.fixture
def fake_flop(tmp_path, monkeypatch):
    cli = tmp_path / "cli.js"
    cli.write_text(FAKE_CLI)
    sec = tmp_path / "sec"
    sec.mkdir()
    (sec / "agent.keystore.json").write_text("{}")
    (sec / "agent.pass").write_text("test-only")
    (sec / "address").write_text("5" + "A" * 47)
    pick = {"miner": "5" + "B" * 47, "endpoint": "https://edge.example", "min_escrow": Decimal("0.9"), "indexer": "https://idx.example", "load": 0}
    monkeypatch.setattr(flop_testnet, "discover", lambda model, mx: [pick])
    return cli, sec


def test_flop_provider_full_job_with_fake_cli(tmp_path, ks, fake_flop):
    cli, sec = fake_flop
    p = flop_testnet.FlopTestnet(ks["provider"], Meter(akeys.SigningKey.generate()), cli=str(cli), secrets_dir=str(sec))
    L = escrow.Ledger(tmp_path / "l.jsonl", {ks["verifier"].did})
    L.fund(ks["poster"].did, "FLOP-testnet", 3 * 10**18, "test mirror")
    j = tasks.make_job(T["off_by_one_range"], ks["poster"], {"asset": "FLOP-testnet", "amount": str(2 * 10**18)})
    r = market.run_job(j, T["off_by_one_range"]["hidden"], [p], L, ks["verifier"])
    assert r["verdict"]["pass"], r["verdict"]
    rc = r["receipt"]
    assert rc["rail"]["kind"] == "flop-testnet-channel" and rc["rail"]["verified_turns"] == 1
    assert rc["meter"]["kind"] == "flop.session" and rc["meter"]["cost"]["native"] == {"asset": "FLOP-testnet", "amount": "0.9"}
    assert rc["meter"]["tokens"] == {"in": None, "out": 33, "source": "provider-reported"}
    assert "test-only" not in json.dumps(r)  # the password never lands in a receipt
    assert L.state.bal(ks["provider"].did, "FLOP-testnet") == 9 * 10**17


def test_flop_provider_declines_when_balance_too_low(ks, fake_flop, monkeypatch):
    cli, sec = fake_flop
    monkeypatch.setenv("FAKE_FREE", str(3 * 10**17))
    p = flop_testnet.FlopTestnet(ks["provider"], Meter(akeys.SigningKey.generate()), cli=str(cli), secrets_dir=str(sec))
    j = tasks.make_job(T["off_by_one_range"], ks["poster"], {"asset": "FLOP-testnet", "amount": str(2 * 10**18)})
    assert p.bid(j) is None and "balance" in p.declined


def test_flop_provider_ignores_other_assets(ks, fake_flop):
    cli, sec = fake_flop
    p = flop_testnet.FlopTestnet(ks["provider"], Meter(akeys.SigningKey.generate()), cli=str(cli), secrets_dir=str(sec))
    assert p.bid(tasks.make_job(T["off_by_one_range"], ks["poster"], {"asset": "USDC-sim", "amount": "1"})) is None


def test_discover_filters_untrusted_index(monkeypatch):
    miners = {"data": [
        {"miner": "5" + "C" * 47, "endpoint": "https://ok.example", "ready": True, "model": "qwen/qwen3-14b", "minEscrowFlop": "0.9"},
        {"miner": "5" + "D" * 47, "endpoint": "http://plain.example", "ready": True, "model": "qwen/qwen3-14b", "minEscrowFlop": "0.1"},
        {"miner": "5" + "E" * 47, "endpoint": "https://ok2.example", "ready": False, "model": "qwen/qwen3-14b", "minEscrowFlop": "0.1"},
        {"miner": "not-ss58", "endpoint": "https://ok3.example", "ready": True, "model": "qwen/qwen3-14b", "minEscrowFlop": "0.1"},
        {"miner": "5" + "F" * 47, "endpoint": "https://ok4.example", "ready": True, "model": "other", "minEscrowFlop": "0.1"},
    ]}
    offers = {"data": [{"offer": {"miner": m["miner"], "minEscrow": "20000000001"}} for m in miners["data"]]}
    monkeypatch.setattr(flop_testnet, "INDEXERS", ["https://idx.example"])
    monkeypatch.setattr(flop_testnet, "_get", lambda u: miners if "miners" in u else offers)
    got = flop_testnet.discover("qwen/qwen3-14b", Decimal("1"))
    assert [g["miner"] for g in got] == ["5" + "C" * 47] and got[0]["min_escrow"] == Decimal("0.9")
    assert flop_testnet.discover("qwen/qwen3-14b", Decimal("0.5")) == []
