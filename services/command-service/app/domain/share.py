"""Signed capability tokens for read-only share links.

A share link is public: whoever holds the URL can read the snapshot, with no
tenant header. The token therefore embeds the share id and an HMAC over it,
so a guessed or edited id cannot be redeemed. Expiry and revocation are
checked against the stored row; the signature only proves the id is ours.
"""

from __future__ import annotations

import hashlib
import hmac


def sign(share_id: str, secret: str) -> str:
    digest = hmac.new(
        secret.encode(), share_id.encode(), hashlib.sha256
    ).hexdigest()
    return f"{share_id}.{digest}"


def verify(token: str, secret: str) -> str | None:
    """The share id a valid token carries, or ``None`` when it is not ours."""
    share_id, _, signature = token.partition(".")
    if not share_id or not signature:
        return None
    expected = hmac.new(
        secret.encode(), share_id.encode(), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    return share_id
