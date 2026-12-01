import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aimeter import keys as akeys  # noqa: E402
from aimeter.meter import Meter  # noqa: E402

from proofroute import keys  # noqa: E402
from proofroute.providers.base import Completion, Provider  # noqa: E402


class Scripted(Provider):
    """Test provider: returns a fixed answer, metered like a real call. Not used for any board number."""
    venue = "mock"

    def __init__(self, key, answer: str, price: str = "100000", model: str = "mock-model", asset: str = "USDC-sim"):
        super().__init__(key)
        self.answer, self.price, self.model, self.asset = answer, price, model, asset
        self.meter = Meter(akeys.SigningKey.generate())

    def price_for(self, job):
        return {"asset": self.asset, "amount": self.price} if job["max_price"]["asset"] == self.asset else None

    def complete(self, prompt, max_tokens, asset="USDC-sim"):
        import json
        body = json.dumps({"model": self.model, "choices": [{"message": {"content": self.answer}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode()
        rec = self.meter.record(provider="mock", provider_kind="self-hosted", kind="openai.chat", request_bytes=prompt.encode(),
                                response_bytes=body, status=200, latency_ms=1, ttfb_ms=None, stream=False)
        return Completion(self.answer, rec, {"kind": "local"}, {"asset": self.asset, "amount": self.price}, "bid")


@pytest.fixture
def ks():
    return {n: keys.SigningKey.generate() for n in ("poster", "verifier", "provider", "other")}
