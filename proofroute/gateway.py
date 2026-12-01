"""OpenAI-SDK-compatible gateway on 127.0.0.1, plus the job endpoints.

  GET  /v1/models                 models from configured providers ("venue/model")
  POST /v1/chat/completions       routed by model; response carries `proofroute.meter` (the aimeter record)
  POST /v1/jobs                   {"task": "<task id>", "model": "<venue/model>"} -> job, bid, receipt, verdict, settlement
  GET  /v1/board                  board.json over this gateway's run log
Non-streaming only in v0. Loopback only; browser Origins refused.
"""
from __future__ import annotations

import ipaddress
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import board, escrow, keys, market, tasks
from .providers.base import Provider


class Gateway:
    def __init__(self, providers: dict[str, Provider], ledger: escrow.Ledger, poster: keys.SigningKey, verifier: keys.SigningKey,
                 runs: Path, job_price: dict):
        self.providers, self.ledger, self.poster, self.verifier, self.runs, self.job_price = providers, ledger, poster, verifier, runs, job_price
        self.tasks = {t["id"]: t for t in tasks.all_tasks()}

    def chat(self, body: dict) -> tuple[int, dict]:
        p = self.providers.get(str(body.get("model")))
        if p is None:
            return 404, {"error": {"message": f"unknown model; try GET /v1/models", "type": "invalid_request_error"}}
        if body.get("stream"):
            return 400, {"error": {"message": "stream is not supported in v0", "type": "invalid_request_error"}}
        msgs = body.get("messages") or []
        prompt = "\n\n".join(str(m.get("content", "")) for m in msgs if isinstance(m, dict))
        c = p.complete(prompt, int(body.get("max_tokens") or 512))
        m = c.meter
        return 200, {"id": f"pr-{m['id'][:24]}", "object": "chat.completion", "created": m["ts_ms"] // 1000, "model": body["model"],
                     "choices": [{"index": 0, "message": {"role": "assistant", "content": c.text}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": m["tokens"]["in"], "completion_tokens": m["tokens"]["out"],
                               "total_tokens": (m["tokens"]["in"] or 0) + (m["tokens"]["out"] or 0)},
                     "proofroute": {"meter": m, "rail": c.rail}}

    def job(self, body: dict) -> tuple[int, dict]:
        t = self.tasks.get(str(body.get("task")))
        p = self.providers.get(str(body.get("model")))
        if t is None or p is None:
            return 404, {"error": {"message": "unknown task or model", "type": "invalid_request_error"}}
        price = self.job_price if p.venue != "flop-testnet" else {"asset": "FLOP-testnet", "amount": str(2 * 10**18)}
        j = tasks.make_job(t, self.poster, price)
        r = market.run_job(j, t["hidden"], [p], self.ledger, self.verifier, log=self.runs, task_id=t["id"])
        return 200, {k: r[k] for k in ("job", "bid", "receipt", "verdict", "settle")}


def make_handler(gw: Gateway):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, code: int, obj: dict):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _ok(self) -> bool:
            if not ipaddress.ip_address(self.client_address[0]).is_loopback or self.headers.get("Origin"):
                self._send(403, {"error": {"message": "loopback, non-browser clients only"}})
                return False
            return True

        def do_GET(self):
            if not self._ok():
                return
            path = self.path.split("?")[0].rstrip("/")
            if path == "/v1/models":
                return self._send(200, {"object": "list", "data": [{"id": k, "object": "model", "created": int(time.time()), "owned_by": p.venue}
                                                                   for k, p in gw.providers.items()]})
            if path == "/v1/board":
                rows = board.load_runs([gw.runs]) if gw.runs.exists() else []
                return self._send(200, board.build(rows, "this gateway's runs"))
            self._send(404, {"error": {"message": "not found"}})

        def do_POST(self):
            if not self._ok():
                return
            n = int(self.headers.get("content-length") or 0)
            if n > 1 << 20:
                return self._send(413, {"error": {"message": "body too large"}})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._send(400, {"error": {"message": "invalid JSON"}})
            path = self.path.split("?")[0].rstrip("/")
            try:
                if path in ("/v1/chat/completions", "/chat/completions"):
                    return self._send(*gw.chat(body))
                if path == "/v1/jobs":
                    return self._send(*gw.job(body))
            except Exception as e:  # provider/network failure: report the class, never internals or keys
                return self._send(502, {"error": {"message": f"provider error: {type(e).__name__}"}})
            self._send(404, {"error": {"message": "not found"}})
    return H


def serve(gw: Gateway, port: int = 8790) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(gw))
