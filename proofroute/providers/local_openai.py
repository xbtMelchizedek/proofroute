"""Any OpenAI-compatible server you run yourself (llama.cpp, vLLM, Ollama's /v1). Price 0: no per-call charge."""
from __future__ import annotations

from pathlib import Path

from aimeter.meter import Meter

from .. import schema
from .base import Completion, Provider


class LocalOpenAI(Provider):
    venue = "local"

    def __init__(self, key, meter: Meter, base_url: str, model: str, pid_file: str | None = None, label: str = "local-llama.cpp"):
        super().__init__(key)
        self.meter, self.base_url, self.model, self.pid_file, self.label = meter, base_url.rstrip("/"), model, pid_file, label

    def price_for(self, job):
        asset = job["max_price"]["asset"]
        return {"asset": asset, "amount": "0"} if asset in schema.ASSETS else None

    def _pid(self) -> int | None:
        try:
            return int(Path(self.pid_file).read_text().strip()) if self.pid_file else None
        except (OSError, ValueError):
            return None

    def complete(self, prompt: str, max_tokens: int, asset: str = "USDC-sim") -> Completion:
        payload = {"model": self.model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens, "temperature": 0}
        j, rec = self.meter.post(f"{self.base_url}/v1/chat/completions", payload, provider=self.label, provider_kind="self-hosted", pid=self._pid())
        text = ""
        try:
            text = j["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            pass
        return Completion(text, rec, {"kind": "local"}, {"asset": asset, "amount": "0"}, "self-hosted")
