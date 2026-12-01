from __future__ import annotations

import time
from dataclasses import dataclass

from .. import keys, schema


@dataclass
class Completion:
    text: str
    meter: dict            # aimeter.record/0, signed by the gateway's meter key
    rail: dict             # how the provider was paid, if at all
    price: dict            # {asset, amount} actually charged for this call
    basis: str             # bid | flop-channel-escrow | self-hosted


class Provider:
    venue = "mock"
    model = "unknown"

    def __init__(self, key: keys.SigningKey):
        self.key = key

    def price_for(self, job: dict) -> dict | None:
        """Price in the job's asset, or None to decline."""
        raise NotImplementedError

    def complete(self, prompt: str, max_tokens: int) -> Completion:
        raise NotImplementedError

    def bid(self, job: dict, ttl_ms: int = 600_000) -> dict | None:
        price = self.price_for(job)
        if price is None:
            return None
        now = int(time.time() * 1000)
        return schema.sign("bid", {"v": "proofroute.bid/0", "job": job["id"], "provider": self.key.did, "venue": self.venue,
                                   "model": self.model, "price": price, "created_ms": now, "expires_ms": now + ttl_ms}, self.key)
