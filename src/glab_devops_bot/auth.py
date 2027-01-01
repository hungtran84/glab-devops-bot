"""Slack user email allowlist enforcement."""

from __future__ import annotations

import logging
import time
from typing import Any

logger = logging.getLogger(__name__)


class SlackAuthorizer:
    """Checks whether a Slack user ID belongs to an allowlisted email."""

    def __init__(self, allowed_emails: tuple[str, ...], cache_ttl_seconds: int = 300) -> None:
        self.allowed_emails = frozenset(e.strip().lower() for e in allowed_emails if e.strip())
        self.cache_ttl_seconds = cache_ttl_seconds
        self._cache: dict[str, tuple[str, float]] = {}

    def is_allowed(self, user_id: str | None, client: Any) -> bool:
        if not user_id or not self.allowed_emails:
            return False
        email = self._resolve_email(user_id, client)
        allowed = bool(email and email in self.allowed_emails)
        if not allowed:
            logger.warning(
                "Unauthorized Slack user denied",
                extra={"event": "auth_denied", "user_id": user_id},
            )
        return allowed

    def _resolve_email(self, user_id: str, client: Any) -> str:
        now = time.monotonic()
        cached = self._cache.get(user_id)
        if cached and cached[1] > now:
            return cached[0]
        try:
            resp = client.users_info(user=user_id)
            profile = (resp.get("user") or {}).get("profile") or {}
            email = str(profile.get("email") or "").strip().lower()
        except Exception:
            logger.exception(
                "Failed to resolve Slack user email",
                extra={"event": "auth_lookup_error", "user_id": user_id},
            )
            return ""
        self._cache[user_id] = (email, now + self.cache_ttl_seconds)
        return email
