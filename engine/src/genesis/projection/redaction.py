"""Public projection text redaction and safety checks (§24.8)."""

from __future__ import annotations

from genesis.cognition.nvidia import sanitize_public_text


def safe_public_speech(raw_text: str | None, max_chars: int = 400) -> tuple[str, bool]:
    if not raw_text:
        return "", False
    cleaned, withheld, _ = sanitize_public_text(raw_text, max_chars=max_chars)
    return cleaned, withheld
