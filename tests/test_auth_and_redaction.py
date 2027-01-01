"""Unit tests for Slack allowlist auth and email redaction."""

from glab_devops_bot.auth import SlackAuthorizer
from glab_devops_bot.redaction import mask_email, redact_emails_in_text


class FakeSlackClient:
    def __init__(self, emails: dict[str, str]) -> None:
        self.emails = emails
        self.calls = 0

    def users_info(self, user: str) -> dict:
        self.calls += 1
        return {"user": {"profile": {"email": self.emails.get(user, "")}}}


def test_authorizer_allows_only_allowlisted_email() -> None:
    client = FakeSlackClient({"U1": "hungtran177@gmail.com", "U2": "other@example.com"})
    auth = SlackAuthorizer(("hungtran177@gmail.com",))
    assert auth.is_allowed("U1", client) is True
    assert auth.is_allowed("U1", client) is True
    assert client.calls == 1  # cached
    assert auth.is_allowed("U2", client) is False
    assert auth.is_allowed(None, client) is False


def test_email_redaction() -> None:
    masked = mask_email("hungtran177@gmail.com")
    assert "hungtran177" not in masked
    assert masked.startswith("h***@gmail.com (id:")
    text = "User alice@example.com failed lab"
    redacted = redact_emails_in_text(text)
    assert "alice@example.com" not in redacted
    assert "a***@example.com" in redacted
