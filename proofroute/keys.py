"""Ed25519 keys as did:key, adapted from xbtMelchizedek/agentwork (same author).

Seeds live in a mode-600 file outside the repo. repr() never shows secret bytes.
"""
from __future__ import annotations

import base64
import os
import re
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_IDX = {c: i for i, c in enumerate(_B58)}
DID_RE = re.compile(r"^did:key:z6Mk[1-9A-HJ-NP-Za-km-z]{44}$")
SIG_RE = re.compile(r"^[A-Za-z0-9_-]{85}[AQgw]$")
CODEC = b"\xed\x01"
DEFAULT_DIR = Path(os.environ.get("PROOFROUTE_KEYS", Path.home() / ".proofroute" / "keys"))


class KeyError_(ValueError):
    pass


def _b58e(b: bytes) -> str:
    n = int.from_bytes(b, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(b) - len(b.lstrip(b"\0"))) + out


def _b58d(s: str) -> bytes:
    n = 0
    for ch in s:
        if ch not in _IDX:
            raise KeyError_("not base58btc")
        n = n * 58 + _IDX[ch]
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\0" * (len(s) - len(s.lstrip("1"))) + body


def did_from_public(pub: bytes) -> str:
    if len(pub) != 32:
        raise KeyError_("ed25519 public key must be 32 bytes")
    return "did:key:z" + _b58e(CODEC + pub)


def public_key(did: str) -> bytes:
    if not isinstance(did, str) or not DID_RE.fullmatch(did):
        raise KeyError_("bad did:key")
    raw = _b58d(did[len("did:key:z"):])
    if len(raw) != 34 or not raw.startswith(CODEC):
        raise KeyError_("bad did:key: ed25519 only")
    return raw[2:]


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


class SigningKey:
    __slots__ = ("_sk", "did")

    def __init__(self, sk: Ed25519PrivateKey):
        self._sk = sk
        self.did = did_from_public(sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))

    @classmethod
    def generate(cls) -> "SigningKey":
        return cls(Ed25519PrivateKey.generate())

    @classmethod
    def from_seed(cls, seed: bytes) -> "SigningKey":
        if len(seed) != 32:
            raise KeyError_("seed must be 32 bytes")
        return cls(Ed25519PrivateKey.from_private_bytes(seed))

    def sign(self, msg: bytes) -> str:
        return _b64u(self._sk.sign(msg))

    def __repr__(self) -> str:
        return f"SigningKey(did={self.did!r})"


def verify(did: str, sig: str, msg: bytes) -> bool:
    try:
        pub = public_key(did)
    except KeyError_:
        return False
    if not isinstance(sig, str) or not SIG_RE.fullmatch(sig):
        return False
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(base64.urlsafe_b64decode(sig + "=="), msg)
        return True
    except (InvalidSignature, ValueError):
        return False


def load_or_create(name: str, keydir: Path | None = None) -> SigningKey:
    """Load <keydir>/<name>.seed, or create it with mode 600. Refuses a looser mode."""
    if not re.fullmatch(r"[a-z0-9-]{1,40}", name):
        raise KeyError_("bad key name")
    d = Path(keydir or DEFAULT_DIR)
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    p = d / f"{name}.seed"
    if p.exists():
        if p.stat().st_mode & 0o077:
            raise KeyError_(f"{p} must be mode 600")
        return SigningKey.from_seed(p.read_bytes())
    sk = Ed25519PrivateKey.generate()
    from cryptography.hazmat.primitives.serialization import NoEncryption, PrivateFormat
    seed = sk.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(seed)
    return SigningKey(sk)
