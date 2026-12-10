"""Salted API-key hashing and constant-time comparison helpers."""

from __future__ import annotations

import hashlib
import hmac


def hash_api_key(api_key: str, salt: str) -> str:
    if not salt:
        raise ValueError("API key hash salt must not be empty")
    return hmac.new(salt.encode("utf-8"), api_key.encode("utf-8"), hashlib.sha256).hexdigest()


def api_key_matches(raw: str, stored_hash: str, salt: str) -> bool:
    return hmac.compare_digest(hash_api_key(raw, salt), stored_hash)
