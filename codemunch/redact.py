"""Defense-in-depth secret redaction for tool responses.

Every text file in a repo can reach a response, so the patterns cover
config formats (YAML, TOML, INI, .env, shell) as well as code. The
built-in skip list in `paths.py` keeps known credential files out of
the index; this is the second line.
"""
from __future__ import annotations
import re

# Key names that mark a credential, matched anywhere in the key, so
# DB_PASSWORD, apiKey and npm's _authToken count.
_KEY = (r"(?:passw(?:or)?d|passphrase|pwd|secret|token|api[_-]?key|apikey"
        r"|access[_-]?key|private[_-]?key|preshared[_-]?key)")

# Unquoted values that are code or config plumbing, not secrets: a
# value that starts with interpolation or a placeholder (`$X`, `${x}`,
# `{{ x }}`, `%(x)s`, `<x>`), a call or subscript (`get_token()`,
# `env["X"]`), a number, a CamelCase type name, or a digit-free name
# with `.`, `_` or `/` in it (`next_token`, `settings.SECRET_KEY`,
# `/a/path`). A digit-free plain word is still redacted.
_NOT_SECRET = re.compile(
    r"^[$%<{@]|^[A-Za-z_][\w.]*[\[(]|^[\d.]+$|^[A-Z][a-z]+(?:[A-Z][a-z]+)+$"
    r"|^(?=[^\d]*[._/])[A-Za-z_./\-]+$")


def _unquoted(m: re.Match) -> str:
    value = m.group(3)
    if _NOT_SECRET.search(value):
        return m.group(0)
    return f"{m.group(1)}{m.group(2)}<REDACTED:credential>"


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
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"
        r"[\s\S]*?-----END (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"
    ), "<REDACTED:private_key>"),
    # Tokens with a fixed vendor prefix: GitHub, npm, Slack, GitLab,
    # Google API keys, and `sk-` style API keys.
    (re.compile(
        r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}"
        r"|npm_[A-Za-z0-9]{30,}|xox[abeoprs]-[A-Za-z0-9-]{10,}"
        r"|glpat-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{35}"
        r"|sk-(?:[a-z]+-)?[A-Za-z0-9_-]{20,})"
    ), "<REDACTED:token>"),
    # user:password@ in a URL (git credentials, database URLs)
    (re.compile(
        r"\b([a-zA-Z][a-zA-Z0-9+.-]{0,30}://[^/\s:@]{1,256}):([^@\s/]{1,256})@"
    ), r"\1:<REDACTED:password>@"),
    # Authorization: Bearer|Basic|Token <value>
    (re.compile(
        r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?(?:bearer|basic|token)\s+)"
        r"(?!<REDACTED:)[A-Za-z0-9._~+/=-]{8,}"
    ), r"\1<REDACTED:auth>"),
    # AWS secret heuristic: 40-char base64 in aws_secret-ish context
    (re.compile(
        r"(?i)(aws[_-]?secret[_-]?(?:access[_-]?)?key)\s*[:=]\s*['\"]"
        r"([A-Za-z0-9/+=]{40})['\"]"
    ), r"\1 = \"<REDACTED:aws_secret>\""),
    # Quoted credential: password = "...", "apiKey": "...", token: '...'
    # Negative lookahead prevents double-redacting already-replaced values.
    (re.compile(
        r"(?i)(" + _KEY + r"[\"']?\s*[:=]\s*)"
        r"(['\"])(?!<REDACTED:)[^'\"\n]{8,}\2"
    ), r"\1\2<REDACTED:credential>\2"),
    # Unquoted credential in YAML, TOML, INI, .env and shell:
    # `password: x`, `export API_TOKEN=x`, `PrivateKey = x`.
    (re.compile(
        r"(?i)(\b[\w.-]{0,40}" + _KEY + r"[\w.-]{0,40})(\s*[:=]\s*)"
        r"(?![\"'<])([^\s\"'`,;#]{8,})"
    ), _unquoted),
]


def redact(text: str) -> str:
    """Apply all redaction patterns in order; return cleaned text."""
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
