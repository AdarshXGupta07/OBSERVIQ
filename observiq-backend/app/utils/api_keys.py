"""
API key generation and hashing.

Keys are shown to the user exactly once at registration. Only the SHA-256
hash is stored, so a leaked database cannot be replayed against the API.
The prefix is kept in plaintext purely so the dashboard can display
"oiq_a1b2c3de..." without holding the real key.
"""

import hashlib
import secrets

KEY_PREFIX = "oiq_"
PREFIX_DISPLAY_LENGTH = 12


def generate_api_key() -> tuple[str, str, str]:
    """Return (raw_key, sha256_hash, display_prefix). The raw key is never stored."""
    raw_key = f"{KEY_PREFIX}{secrets.token_hex(32)}"
    return raw_key, hash_api_key(raw_key), raw_key[:PREFIX_DISPLAY_LENGTH]


def hash_api_key(raw_key: str) -> str:
    """
    SHA-256, not bcrypt.

    Deliberate: this runs on every authenticated request, and the input is
    256 bits of CSPRNG output rather than a guessable password, so a slow
    KDF would buy nothing but latency.
    """
    return hashlib.sha256(raw_key.encode()).hexdigest()
