"""Defense-in-depth secret redaction for tool responses."""
from __future__ import annotations
import re

# Order matters: more specific patterns first.
_PATTERNS = [
    # AWS access key ID (very specific, low false positive rate)
    (re.compile(r"AKIA[0-9A-Z]{16}"), "<REDACTED:aws_key>"),
    # JWT (header.payload.sig in eyJ...eyJ... form)
    (re.compile(
        r"eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"
    ), "<REDACTED:jwt>"),
    # PEM private key block (multi-line)
    (re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"
        r"[\s\S]*?-----END (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"
    ), "<REDACTED:private_key>"),
    # AWS secret heuristic: 40-char base64 in aws_secret-ish context
    (re.compile(
        r"(?i)(aws[_-]?secret[_-]?(?:access[_-]?)?key)\s*[:=]\s*['\"]"
        r"([A-Za-z0-9/+=]{40})['\"]"
    ), r"\1 = \"<REDACTED:aws_secret>\""),
    # Generic credential assignment: password/secret/token/api_key = "..."
    # Negative lookahead prevents double-redacting already-replaced values.
    (re.compile(
        r"(?i)(password|secret|token|api[_-]?key)\s*[:=]\s*"
        r"['\"](?!<REDACTED:)([^'\"\n]{8,})['\"]"
    ), r"\1 = \"<REDACTED:credential>\""),
]


def redact(text: str) -> str:
    """Apply all redaction patterns in order; return cleaned text."""
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
