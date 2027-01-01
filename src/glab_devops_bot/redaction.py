"""Email masking and hashing helpers so PII is never leaked to LLMs or logs."""

from __future__ import annotations

import hashlib
import re

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def mask_email(email: str) -> str:
    """Return a masked + short-hashed representation of an email address."""
    clean = (email or "").strip().lower()
    if not clean or "@" not in clean:
        return "unknown"
    local, domain = clean.split("@", 1)
    prefix = local[0] if local else "*"
    digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()[:8]
    return f"{prefix}***@{domain} (id:{digest})"


def redact_emails_in_text(text: str) -> str:
    """Replace any email addresses found in arbitrary text with masked versions."""
    if not text:
        return text
    return EMAIL_RE.sub(lambda m: mask_email(m.group(0)), text)
