#!/usr/bin/env python3
"""Zero-dependency Secret & PII Redaction Engine with Pluggable RedactionHook ABC.

Lite built-in default: RegexRedactionHook (pure Python stdlib, masks API keys,
GitHub tokens, Bearer tokens, private key blocks, DB URIs with credentials, and
sensitive env assignments).
Heavy opt-in: Register any external RedactionHook implementation (e.g. Gitleaks/
TruffleHog wrapper) via set_redaction_hook(); missing/failing hooks fall back
gracefully to RegexRedactionHook.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import Any


class RedactionHook(ABC):
    """Abstract interface for Lite/Heavy secret redaction backends."""

    @abstractmethod
    def redact_text(self, text: str) -> tuple[str, int]:
        """Return (redacted_text, replacement_count)."""

    def redact_obj(self, obj: Any) -> tuple[Any, int]:
        """Recursively redact strings inside dicts/lists/tuples."""
        if isinstance(obj, str):
            return self.redact_text(obj)
        if isinstance(obj, list):
            total = 0
            out = []
            for item in obj:
                red, cnt = self.redact_obj(item)
                out.append(red)
                total += cnt
            return out, total
        if isinstance(obj, tuple):
            total = 0
            out = []
            for item in obj:
                red, cnt = self.redact_obj(item)
                out.append(red)
                total += cnt
            return tuple(out), total
        if isinstance(obj, dict):
            total = 0
            out = {}
            for k, v in obj.items():
                red, cnt = self.redact_obj(v)
                out[k] = red
                total += cnt
            return out, total
        return obj, 0


class RegexRedactionHook(RedactionHook):
    """Zero-dependency stdlib regex redactor for high-risk secrets and credentials."""

    PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
        (
            "private_key_block",
            re.compile(
                r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
                re.MULTILINE,
            ),
            "[REDACTED:PRIVATE_KEY]",
        ),
        (
            "aws_access_key",
            re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
            "[REDACTED:AWS_KEY]",
        ),
        (
            "github_token",
            re.compile(r"\b(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|gho_[A-Za-z0-9]{20,}|ghs_[A-Za-z0-9]{20,})\b"),
            "[REDACTED:GITHUB_TOKEN]",
        ),
        (
            "google_api_key",
            re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"),
            "[REDACTED:GOOGLE_API_KEY]",
        ),
        (
            "openai_anthropic_key",
            re.compile(r"\b(sk-ant-[A-Za-z0-9\-_]{16,}|sk-proj-[A-Za-z0-9\-_]{16,}|sk-[A-Za-z0-9]{20,})\b"),
            "[REDACTED:API_KEY]",
        ),
        (
            "bearer_token",
            re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]{16,}=*"),
            "Bearer [REDACTED:TOKEN]",
        ),
        (
            "db_uri_credentials",
            re.compile(r"\b(postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://([^:/\s@]+):([^@\s/]+)@"),
            r"\1://\2:[REDACTED:PASSWORD]@",
        ),
        (
            "sensitive_kv_assignment",
            re.compile(
                r"(?i)\b([A-Z0-9_]*(?:API_KEY|SECRET_KEY|ACCESS_TOKEN|AUTH_TOKEN|PRIVATE_KEY|PASSWORD|PASSWD))\s*([=:])\s*(['\"]?)([^\s'\",;]{8,})\3"
            ),
            r"\1\2\3[REDACTED:SECRET]\3",
        ),
    ]

    def redact_text(self, text: str) -> tuple[str, int]:
        if not text:
            return text, 0
        out = text
        total = 0
        for _name, pat, repl in self.PATTERNS:
            out, count = pat.subn(repl, out)
            total += count
        return out, total


_DEFAULT_HOOK: RedactionHook = RegexRedactionHook()
_ACTIVE_HOOK: RedactionHook = _DEFAULT_HOOK


def get_redaction_hook() -> RedactionHook:
    return _ACTIVE_HOOK


def set_redaction_hook(hook: RedactionHook | None) -> None:
    global _ACTIVE_HOOK
    _ACTIVE_HOOK = hook if isinstance(hook, RedactionHook) else _DEFAULT_HOOK


def redact_text(text: str) -> tuple[str, int]:
    try:
        return _ACTIVE_HOOK.redact_text(text)
    except Exception:
        return _DEFAULT_HOOK.redact_text(text)


def redact_obj(obj: Any) -> tuple[Any, int]:
    try:
        return _ACTIVE_HOOK.redact_obj(obj)
    except Exception:
        return _DEFAULT_HOOK.redact_obj(obj)
