"""Secret redaction for tool responses: a best-effort second layer
behind the skip list. It masks common credential shapes and misses
others.

Modes, picked by file type (`mode_for`):

- `config` (.env, YAML, TOML, INI, properties, JSON, Make, shell, other
  plain text): any value assigned to a credential key is masked, quoted
  or not.
- `code` (source files): only a quoted literal assigned to a credential
  key is masked, so `tokens: Vec<Token>` and signatures stay as written.
- `markdown`: code mode, plus config mode for fences tagged as shell or
  config files and for inline `KEY=value` spans.
- `patch`: each hunk in the mode of the file it changes.

All modes mask secret-shaped values whatever the key: private key
blocks, provider tokens, `user:pass@` in URLs, Authorization headers.

Every pattern runs in linear time: matches start only at the start of a
run (lookbehind), and repeats are single classes or bounded. No
replacement adds or removes a newline, so line numbers still hold after
redaction. Already masked values are left alone, so a second pass
changes nothing.
"""
from __future__ import annotations
import os
import re

CODE = "code"
CONFIG = "config"
MARKDOWN = "markdown"
PATCH = "patch"

_CONFIG_LANGS = frozenset({"yaml", "toml", "make", "shell", "text"})

# Unsupported languages land in `text`; their files are code, not config.
_CODE_EXTS = frozenset({
    ".go", ".rb", ".php", ".cs", ".swift", ".scala", ".dart", ".m", ".mm",
    ".pl", ".pm", ".r", ".ex", ".exs", ".erl", ".hrl", ".hs", ".clj",
    ".cljs", ".fs", ".fsx", ".vb", ".zig", ".nim", ".jl", ".groovy",
    ".gradle", ".html", ".htm", ".css", ".scss", ".sass", ".less", ".vue",
    ".svelte", ".sql", ".el", ".ml", ".mli", ".d", ".v", ".sv", ".vhd",
    ".hlsl", ".wgsl", ".metal", ".cu", ".asm", ".s",
})


def mode_for(language: str | None, path: str = "") -> str:
    """Redaction mode for a file from its index language and name."""
    if language in (MARKDOWN, PATCH):
        return language
    if language not in _CONFIG_LANGS:
        return CODE if language else CONFIG
    if language == "text":
        if os.path.splitext(path)[1].lower() in _CODE_EXTS:
            return CODE
    return CONFIG


# Credential words, matched as whole key segments: DB_PASSWORD,
# db.password, db-token, apiKey, _authToken.
_WORDS = frozenset({
    "password", "passwd", "passphrase", "pwd", "secret", "token",
    "credential", "apikey", "privatekey", "secretkey", "accesskey",
    "authtoken", "accesstoken", "refreshtoken", "clientsecret",
})
# Too common in code to count alone there (`render_pass`, JSX `key=`,
# `auth="basic"`, `private: true`): config mode only, except a `key`
# with a qualifier such as `api_key` or `signingKey`.
_CONFIG_WORDS = frozenset({"pass", "key", "auth", "private", "credentials"})
_KEY_QUALIFIERS = frozenset({
    "api", "access", "secret", "private", "signing", "sign", "encryption",
    "encrypt", "decryption", "master", "client", "app", "auth", "license",
    "licence", "session", "ssh", "deploy", "account", "service", "shared",
    "preshared", "hmac", "jwt", "consumer", "subscription", "storage",
    "crypto", "cipher", "aes", "webhook", "admin", "root", "recovery",
})
# Trailing segments that keep the key a credential: SECRET_KEY_BASE,
# DB_PASSWORD_PROD, API_KEY_V2.
_TAIL = frozenset({"base", "b64", "base64", "hex", "prod", "production",
                   "dev", "staging", "stage", "test", "live", "ro", "rw",
                   "old", "new"})
_TAG = re.compile(r"(?:v?\d+)$")
# Run-together names: PGPASSWORD, GITHUBTOKEN. Strong words only;
# `pass`, `key` and `auth` end `bypass`, `hotkey` and `oauth`.
_SUFFIXES = ("password", "passwd", "passphrase", "secret", "token")
# Directives whose value follows a space: redis.conf `requirepass x`.
_SPACE_KEYS = frozenset({"requirepass", "masterauth"})

# Every key rule needs one of these in the line; other lines are
# skipped, which keeps redaction of a whole file cheap.
_HINT_WORDS = ("pass", "pwd", "secret", "token", "key", "auth", "credential",
               "private")
_HINT = re.compile(r"(?i)" + "|".join(_HINT_WORDS))

_SPLIT = re.compile(r"[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _is_key(name: str, config: bool) -> bool:
    segs = [s.lower() for s in _SPLIT.split(name) if s]
    while len(segs) > 1 and (segs[-1] in _TAIL or _TAG.match(segs[-1])):
        segs.pop()
    if segs[-3:] == ["access", "key", "id"]:
        return True
    # Helm `existingSecret: db-creds` names a Secret object.
    if not segs or segs[0] == "existing":
        return False
    last = segs[-1]
    if last[-1:].isdigit() and not last.isdigit():
        last = last.rstrip("0123456789")  # PASSWORD2
    if last in _WORDS or last.endswith(_SUFFIXES):
        return True
    if last in _CONFIG_WORDS:
        return config or (
            last == "key" and len(segs) > 1 and segs[-2] in _KEY_QUALIFIERS)
    return False


_NOT_VALUES = frozenset({
    "", "true", "false", "yes", "no", "on", "off", "null", "none", "nil",
    "~", "undefined", "required", "optional",
    # GitHub Actions `permissions: id-token: write`, `password_auth: disabled`.
    "read", "write", "disabled", "enabled", "inherit",
})
# Interpolation and placeholders: $X, ${x}, {{ x }}, %(x)s, <x>, `cmd`,
# ***, xxx, an already masked value.
_PLACEHOLDER = re.compile(r"[$`{]|%\(|%s$|<.*>$|\*+$|[xX]+$|\.\.\.$")
_PATH = re.compile(r"(?:/|\./|\.\./|~/)[\w./-]*$")
_ENV_NAME = re.compile(r"[A-Z][A-Z_]*$")
_PLAIN_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]{0,30}://[^@\s]*$")
_SMALL_NUMBER = re.compile(r"\d{1,3}$")
# A call or subscript: `getItem("x")`, `os.environ["X"]`.
_CALL = re.compile(r"[A-Za-z_][\w.]*[\[(]")
# Kubernetes label keys: `key: app.kubernetes.io/name`.
_LABEL_KEY = re.compile(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}/[A-Za-z0-9._-]+$")
_LOWER_WORDS = re.compile(r"[a-z]+(?:[ _-][a-z]+)*$")
# Names, not values: `EXTRA_SECRET = "extra.secret"`, `"x-api-key"`.
_LOWER_NAME = re.compile(r"[a-z]+(?:[._-][a-z]+)+$")
# A Secret's key name: `adminPasswordKey: admin-password`.
_KEBAB = re.compile(r"[a-z]+(?:-[a-z]+)+$")
# A cache or selector key: `key: npm-cache-v1`.
_KEBAB_NAME = re.compile(r"[a-z]+(?:-[a-z0-9]+)+$")
# UI text that names the credential: "Enter your password".
_LABEL = re.compile(r"(?i)\b(?:password|passphrase|secret|token|key|pin)s?\b")
_ANSI = ("\\033[", "\\e[", "\\x1b[", "\\u001b[")
# Dependency versions: `"jsonwebtoken": "^9.0.2"`, `google-auth = "2.29.0"`.
_VERSION = re.compile(r"(?:[~^<>=!]{0,3}v?\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.-]{1,30})?|\*|latest)$")
# Tokenizer special tokens: `pad_token = "[PAD]"`.
_SPECIAL_TOKEN = re.compile(r"\[[A-Z]{2,10}\]$")
_SECRETISH = re.compile(r"(?=[^\s]*[A-Za-z])(?=[^\s]*\d)[^\s]{8,}$")


def _exempt(value: str, key: str, config: bool) -> bool:
    v = value.strip()
    low = v.lower()
    if (low in _NOT_VALUES or low in _WORDS or low in _CONFIG_WORDS
            or low == key.lower()):
        return True
    if (_PLACEHOLDER.match(v) or _PATH.match(v) or _ENV_NAME.match(v)
            or _PLAIN_URL.match(v) or _SMALL_NUMBER.match(v)
            or _LABEL_KEY.match(v) or _CALL.match(v)):
        return True
    if (" " in v and _LABEL.search(v)) or any(a in v for a in _ANSI):
        return True
    if _VERSION.match(v) or _SPECIAL_TOKEN.match(v):
        return True
    segs = [s.lower() for s in _SPLIT.split(key) if s] or [""]
    if segs[-1] == "key" and _KEBAB.match(v):
        return True
    if config:
        # A bare `key:` or `auth:` (k8s selectors, cache keys, `auth =
        # ldap`) counts only with a value that looks generated.
        if segs in (["key"], ["auth"]) and (
                _KEBAB_NAME.match(v) or not _SECRETISH.match(v)):
            return True
        return False
    if len(v) < 4 or _LOWER_NAME.match(v):
        return True
    # Lexers: `token = "identifier"`.
    if segs[-1] == "token" and _LOWER_WORDS.match(v):
        return True
    return False


_MASK = "<REDACTED:credential>"

# --- value shapes, both modes ---------------------------------------

_BEGIN = re.compile(r"-----BEGIN ([A-Z0-9 ]{0,40})-----")


def _key_blocks(text: str) -> str:
    """Mask private key blocks, keeping their newlines. A block with no
    END line is masked to the end of the text: a slice can cut it."""
    if "-----BEGIN " not in text:
        return text
    out = []
    pos = 0
    while True:
        m = _BEGIN.search(text, pos)
        if m is None:
            break
        if "PRIVATE KEY" not in m.group(1):
            out.append(text[pos:m.end()])
            pos = m.end()
            continue
        end = text.find("-----END ", m.end())
        stop = len(text)
        if end != -1:
            close = text.find("-----", end + 9)
            if close != -1:
                stop = close + 5
        block = text[m.start():stop]
        out.append(text[pos:m.start()])
        out.append("<REDACTED:private_key>" + "\n" * block.count("\n"))
        pos = stop
    out.append(text[pos:])
    return "".join(out)


_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|npm_[A-Za-z0-9]{30,}|hf_[A-Za-z0-9]{30,}"
    r"|xox[abeoprs]-[A-Za-z0-9-]{10,}|glpat-[A-Za-z0-9_-]{20,}"
    r"|AIza[0-9A-Za-z_-]{35}|[sr]k_(?:live|test)_[A-Za-z0-9]{10,}"
    r"|sk-[A-Za-z0-9_-]{20,}|pypi-[A-Za-z0-9_-]{50,}"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}(?![0-9A-Z])"
    r"|eyJ[A-Za-z0-9_-]{4,}\.eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}"
    r")")
# Webhook URLs carry their secret in the path.
_WEBHOOK = re.compile(
    r"(?<![\w.-])((?:hooks\.slack\.com/services|discord(?:app)?\.com/api/webhooks)/)"
    r"([A-Za-z0-9_/-]{8,})")
# `Password=x;` in a connection string, after `;` or an opening quote; Azure `AccountKey=`; `?password=x` in a URL; `sshpass -p x`.
_CONN_PASSWORD = re.compile(
    r"(?i)((?:;|(?<=[=:(,\[\s][\"']))[ \t]*(?:password|pwd|accountkey|sharedaccesskey)"
    r"[ \t]*=[ \t]*)([^;\"'\s<][^;\"'\n]*)")
_QUERY_PASSWORD = re.compile(
    r"(?i)(?<=[?&])((?:password|passwd|pwd)=)([^&\s\"'#;<]+)")
_SSHPASS = re.compile(r"(?<![\w-])(sshpass[ \t]+-p[ \t]*)([^\s\"'$<][^\s\"']*)")


def _keyed(m: re.Match) -> str:
    """Mask group 2 after group 1 unless it is a placeholder."""
    value = m.group(2)
    if value.startswith("<REDACTED") or _PLACEHOLDER.match(value):
        return m.group(0)
    return m.group(1) + _MASK


def _token(m: re.Match) -> str:
    t = m.group(0)
    if t.startswith(("AKIA", "ASIA")):
        return "<REDACTED:aws_key>"
    if t.startswith("eyJ"):
        return "<REDACTED:jwt>"
    return "<REDACTED:token>"


# scheme://user:pass@ and scheme://:pass@ (Redis). The password runs to
# the last `@` before the host, so `p@ss` is masked whole.
_URL_USERINFO = re.compile(
    r"(?<![A-Za-z0-9+.-])([A-Za-z][A-Za-z0-9+.-]{0,30}://[^/\s:@]{0,256}:)"
    r"([^\s/]{1,256})@")


def _url(m: re.Match) -> str:
    pw = m.group(2)
    if pw.startswith("<REDACTED") or _PLACEHOLDER.match(pw):
        return m.group(0)
    return f"{m.group(1)}<REDACTED:password>@"


_AUTH_HEADER = re.compile(
    r"(?i)(authorization[\"']?[ \t]*[:=][ \t]*[\"']?(?:bearer|basic|token)[ \t]+)"
    r"([A-Za-z0-9._~+/=-]{6,})")
_BEARER = re.compile(r"(?i)(?<![\w-])(bearer[ \t]+)([A-Za-z0-9._~+/-]{20,}=*)")
_AWS_SECRET = re.compile(
    r"(?i)(aws[_-]?secret[_-]?(?:access[_-]?)?key[\"']?[ \t]*[:=][ \t]*[\"']?)"
    r"([A-Za-z0-9/+=]{40})(?![A-Za-z0-9/+=])")

# -u user:pass (curl and friends). Numeric uid:gid is not a password.
_USER_FLAG = re.compile(
    r"(?<![\w-])((?:-u|--user)(?:=|[ \t]+)[\"']?[^\s:\"'@/]{1,256}:)"
    r"([^\s\"'@]{1,256})")


def _user_flag(m: re.Match) -> str:
    pw = m.group(2)
    if pw.isdigit() or pw.startswith("<REDACTED") or _PLACEHOLDER.match(pw):
        return m.group(0)
    return m.group(1) + _MASK


# --- key-based rules ------------------------------------------------

# A quoted literal assigned to a key: `password = "x"`, `"token": "x"`,
# `env["API_TOKEN"] = "x"`, `password := "x"`, `val key: String = "x"`.
# The type part is bounded and has no comma, so a later parameter's
# default is not taken for this one's value.
_QUOTED = re.compile(
    r"(?<![\w.-])([A-Za-z_][\w.-]{0,99})"
    r"([\"'`]?\]?[ \t]{0,8}(?::[ \t]{0,8}[\w<>\[\]?&*.' ]{1,40}?)?"
    r"[ \t]{0,8}(?:[:?+]?=|=>|:)[ \t]{0,8}(?:[rRbBuUfF]{1,2}#{0,3}|@)?)"
    r"(?:\"\"\"((?:[^\"\\\n]|\\.|\"(?!\"\"))*)(\"\"\"|\Z)"
    r"|'''((?:[^'\\\n]|\\.|'(?!''))*)('''|\Z)"
    r"|\"((?:[^\"\\\n]|\\.)*)(\"|\Z)|'((?:[^'\\\n]|\\.)*)('|\Z)"
    r"|`([^`\n]*)(`|\Z))")


def _quoted(config: bool):
    def sub(m: re.Match) -> str:
        key = m.group(1)
        for vi in (3, 5, 7, 9, 11):
            if m.group(vi + 1) is not None:
                value, close = m.group(vi), m.group(vi + 1)
                break
        if not _is_key(key, config) or _exempt(value, key, config):
            return m.group(0)
        q = m.string[m.end(2):m.start(vi)]
        return f"{key}{m.group(2)}{q}{_MASK}{close}"
    return sub


# C `#define WIFI_PASSWORD "x"`, PHP `define('DB_PASSWORD', 'x')`.
_DEFINE = re.compile(
    r"((?:#[ \t]*define[ \t]+|\bdefine\([ \t]*[\"'])([A-Za-z_]\w{0,99})"
    r"(?:[ \t]+(?:L|u8|u|U)?|[\"'][ \t]*,[ \t]*))"
    r"(?:\"((?:[^\"\\\n]|\\.)*)\"|'((?:[^'\\\n]|\\.)*)')")


def _define(config: bool):
    def sub(m: re.Match) -> str:
        value = m.group(3) if m.group(3) is not None else m.group(4)
        if not _is_key(m.group(2), config) or _exempt(value, m.group(2), config):
            return m.group(0)
        q = m.string[m.end(1)]
        return f"{m.group(1)}{q}{_MASK}{q}"
    return sub


# --token value, --password=value
_FLAG = re.compile(
    r"(?<![\w-])(--([A-Za-z][\w-]{0,63})(?:=|[ \t]+)[\"']?)([^\s\"'`;|&)]+)")


def _flag(config: bool):
    def sub(m: re.Match) -> str:
        if (_is_key(m.group(2), config)
                and not m.group(3).startswith("-")
                and not _exempt(m.group(3), m.group(2), config)):
            return m.group(1) + _MASK
        return m.group(0)
    return sub


# `KEY=v` inside a command line: `docker run -e DB_PASSWORD=x`,
# `PGPASSWORD=x psql`, `--from-literal=password=x`, `:_authToken=x`.
_INLINE = re.compile(
    r"(?<=[\s\"'=:/])([A-Za-z_][\w.-]{0,99})=([^\s\"'`;|&)<>]+)")


def _inline(m: re.Match) -> str:
    if not _is_key(m.group(1), True) or _exempt(m.group(2), m.group(1), True):
        return m.group(0)
    return f"{m.group(1)}={_MASK}"


# Config lines: `KEY=v`, `key: v`, `export KEY=v`, `- KEY=v`,
# `ENV KEY=v`, `KEY := v` (Make), `"key": 123`, `requirepass v`.
_LINE = re.compile(
    r"([ \t]*(?:-[ \t]+)?"
    r"(?:(?:export|readonly|declare|typeset|local|ENV|ARG|override)[ \t]+"
    r"(?:-[A-Za-z]+[ \t]+)*)?)"
    r"([\"']?)([A-Za-z_][\w.-]{0,99})\2"
    r"([ \t]*(?:\?=|\+=|::?=|!=|=|:)[ \t]*|[ \t]+)"
    r"(.*)")


def _line_value(value: str) -> tuple[str, str]:
    """Split an unquoted config value from a trailing comment or comma."""
    cut = value.find(" #")
    if cut == -1:
        cut = value.find("\t#")
    tail = ""
    if cut != -1:
        value, tail = value[:cut], value[cut:]
    stripped = value.rstrip()
    tail = value[len(stripped):] + tail
    if stripped.endswith(","):
        stripped, tail = stripped[:-1], "," + tail
    return stripped, tail


# YAML anchors and core tags before a value: `&pw x`, `!!str x`. Local
# tags (`!Ref Name`, `!secret name`) name a value kept elsewhere.
_YAML_PROPS = re.compile(r"(?:(?:&|!!)[^\s]{0,100}[ \t]+){1,4}")
# A mapping key or list item: the line after `password:` opens a map.
_YAML_NODE = re.compile(r"[ \t]*(?:[-?](?:[ \t]|$)|[\"']?[\w.-]{1,100}[\"']?[ \t]*:(?:[ \t]|$))")


def _space_ok(m: re.Match, value: str) -> bool:
    """`key value` with a space: redis directives, Dockerfile `ENV K v`,
    `.yarnrc` `"key" "v"`, `.properties` `db.password v`."""
    key = m.group(3)
    if key.lower() in _SPACE_KEYS or "ENV" in m.group(1).split():
        return True
    if m.group(2) and value[:1] in ("\"", "'"):
        return True
    return "." in key and value.strip() != "" and len(value.split()) == 1


def _config_line(body: str) -> tuple[str, object]:
    """Masked line, and what follows: an int indent when a YAML block
    scalar opens, ("next", indent) when the value may be on the next
    line, ("until", quote) inside a TOML multi-line string."""
    m = _LINE.match(body)
    if m is None:
        return body, None
    key, sep, value = m.group(3), m.group(4), m.group(5)
    if sep.strip() == "" and not _space_ok(m, value):
        return body, None
    if not _is_key(key, True) and key.lower() not in _SPACE_KEYS:
        return body, None
    head = body[:m.start(5)]
    props = _YAML_PROPS.match(value)
    if props and not value.startswith("!="):
        head, value = head + props.group(0), value[props.end():]
    if value[:1] in ("|", ">") and (value[1:].strip() == ""
                                     or value[1:].strip() in ("-", "+")):
        return body, len(m.group(1))
    if value.strip() == "" and sep.strip() == ":":
        return body, ("next", len(m.group(1)))
    if value[:3] in ('"""', "'''"):
        close = value.find(value[:3], 3)
        if close == -1:
            rest = value[3:]
            return (f"{head}{value[:3]}{_MASK if rest.strip() else rest}",
                    ("until", value[:3]))
        inner = value[3:close]
        if not inner or _exempt(inner, key, True):
            return body, None
        return f"{head}{value[:3]}{_MASK}{value[close:]}", None
    if value[:1] in ("\"", "'"):
        close = value.find(value[0], 1)
        inner = value[1:] if close == -1 else value[1:close]
        if inner.startswith("<REDACTED") or _exempt(inner, key, True):
            return body, None
        rest = "" if close == -1 else value[close:]
        return f"{head}{value[0]}{_MASK}{rest}", None
    plain, tail = _line_value(value)
    if _exempt(plain, key, True) or plain.startswith(("\"", "'", "[", "!", "*", "&")):
        return body, None
    return f"{head}{_MASK}{tail}", None


def _config_lines(text: str) -> str:
    out = []
    state = None
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        end = line[len(body):]
        if state is not None:
            indent = len(body) - len(body.lstrip(" \t"))
            if isinstance(state, tuple) and state[0] == "until":
                close = body.find(state[1])
                if close == -1:
                    out.append((_MASK if body.strip() else body) + end)
                    continue
                state = None
                out.append((_MASK if body[:close].strip() else "") + body[close:] + end)
                continue
            if not body.strip():
                out.append(line)
                continue
            if isinstance(state, tuple):
                # "next": a YAML plain scalar, not a map. YAML indents
                # with spaces only; a tab is a Make recipe.
                state = None if (indent <= state[1] or "\t" in body[:indent]
                                 or len(body.split()) != 1
                                 or _YAML_NODE.match(body)
                                 or body.lstrip().startswith("#")) else state[1]
            if state is not None and indent > state:
                out.append(body[:indent] + _MASK + end)
                continue
            state = None
        if not _HINT.search(body):
            out.append(line)
            continue
        body, state = _config_line(body)
        out.append(body + end)
    return "".join(out)


# `{user: a, password: b}` and `key = v` inside a TOML inline table,
# but not shell `${TOKEN:-default}`.
_FLOW = re.compile(
    r"(?<=[{,])(?<!\$\{)([ \t]*)([A-Za-z_][\w.-]{0,99})([ \t]*[:=][ \t]*)"
    r"([^\s,}\]\"'][^,}\]\n]*)")


def _flow(m: re.Match) -> str:
    plain = m.group(4).rstrip()
    if not _is_key(m.group(2), True) or _exempt(plain, m.group(2), True):
        return m.group(0)
    return m.group(1) + m.group(2) + m.group(3) + _MASK + m.group(4)[len(plain):]


# A shell default: `${DB_PASSWORD:-x}`, `${TOKEN:=x}`. `${X:?message}`
# is an error text, not a value.
_EXPANSION = re.compile(r"\$\{([A-Za-z_]\w{0,99}):?[-=]([^}\n]{1,200})\}")


def _expansion(m: re.Match) -> str:
    if not _is_key(m.group(1), True) or _exempt(m.group(2), m.group(1), True):
        return m.group(0)
    return m.group(0)[:m.start(2) - m.start()] + _MASK + "}"


# <password>x</password> (Maven settings.xml and the like)
_XML = re.compile(r"<([A-Za-z_][\w.:-]{0,63})>([^<\n]*)</([A-Za-z_][\w.:-]{0,63})>")


def _xml(m: re.Match) -> str:
    name = m.group(1)
    if (name != m.group(3) or not _is_key(name.rsplit(":", 1)[-1], True)
            or _exempt(m.group(2), name, True)):
        return m.group(0)
    return f"<{name}>{_MASK}</{name}>"


# Each value-shape rule runs only when the lower-cased text holds a
# literal the rule needs: `in` is far cheaper than a pattern that
# tries every position.
_SHAPES = [
    (("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "_pat_", "npm_", "hf_", "xox", "glpat-", "aiza", "k_live_",
      "k_test_", "sk-", "pypi-", "akia", "asia", "eyj"), _TOKEN, _token),
    (("://",), _URL_USERINFO, _url),
    (("/services/", "/webhooks/"), _WEBHOOK, r"\1<REDACTED:token>"),
    (("password", "pwd", "accountkey"), _CONN_PASSWORD, _keyed),
    (("password=", "passwd=", "pwd="), _QUERY_PASSWORD, _keyed),
    (("sshpass",), _SSHPASS, r"\1<REDACTED:credential>"),
    (("authorization",), _AUTH_HEADER, r"\1<REDACTED:auth>"),
    (("bearer",), _BEARER, r"\1<REDACTED:auth>"),
    (("aws",), _AWS_SECRET, r"\1<REDACTED:aws_secret>"),
    (("-u",), _USER_FLAG, _user_flag),
]


# --- Markdown and patches ------------------------------------------

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})[ \t]*([\w+-]{0,40})")
_CONFIG_FENCES = frozenset({
    "env", "dotenv", "sh", "bash", "shell", "zsh", "yaml", "yml", "toml",
    "ini", "properties", "conf", "cfg",
})
# Inline code holding an assignment: `DB_PASSWORD=x`.
_SPAN = re.compile(r"`([A-Za-z_][\w.-]{0,99}=[^`\n]{1,200})`")


def _span(m: re.Match) -> str:
    return "`" + _config_line(m.group(1))[0] + "`"


def _markdown(text: str) -> str:
    """Config mode for fenced blocks tagged as shell, env or config
    files, and for inline `KEY=value` spans."""
    lines = text.splitlines(keepends=True)
    out = []
    i = 0
    while i < len(lines):
        m = _FENCE.match(lines[i])
        if m is None:
            line = lines[i]
            if "=" in line and "`" in line:
                line = _SPAN.sub(_span, line)
            out.append(line)
            i += 1
            continue
        fence = m.group(1)
        j = i + 1
        while j < len(lines):
            close = lines[j].strip()
            if close.startswith(fence) and close == fence[0] * len(close):
                break
            j += 1
        body = "".join(lines[i + 1:j])
        if m.group(2).lower() in _CONFIG_FENCES:
            body = redact(body, CONFIG)
        out.append(lines[i])
        out.append(body)
        out.extend(lines[j:j + 1])
        i = j + 1
    return "".join(out)


_DIFF_TARGET = re.compile(r"(?:diff --git a/\S+ b/|\+\+\+ (?:b/)?)(\S{1,4096})")


def _target_mode(path: str) -> str:
    from codemunch.langs import detect  # langs imports this module
    lang = detect(path)
    return mode_for(lang.name if lang is not None else "text", path)


def _patch(text: str) -> str:
    """Redact each hunk in the mode of the file it changes, so a
    `+DB_PASSWORD=x` line added to `.env` gets config mode."""
    out = []
    hunk = []
    mode = CODE
    in_hunk = False

    def flush():
        if not hunk:
            return
        cols = [ln[:1] if ln[:1] in "+- \\" else "" for ln in hunk]
        body = "".join(ln[len(c):] for c, ln in zip(cols, hunk))
        red = redact(body, mode).splitlines(keepends=True)
        if len(red) == len(hunk):
            out.extend(c + r for c, r in zip(cols, red))
        else:
            out.extend(hunk)
        hunk.clear()

    for line in text.splitlines(keepends=True):
        if line.startswith("@@"):
            flush()
            in_hunk = True
            out.append(line)
            continue
        if in_hunk and (line[:1] in "+- \\" or line in ("\n", "\r\n")):
            hunk.append(line)
            continue
        flush()
        in_hunk = False
        m = _DIFF_TARGET.match(line)
        if m is not None and m.group(1) != "/dev/null":
            mode = _target_mode(m.group(1))
        out.append(line)
    flush()
    return "".join(out)


def redact(text: str, mode: str = CODE) -> str:
    """Mask secrets in text. mode is CODE, CONFIG, MARKDOWN or PATCH;
    see the module doc."""
    if mode == MARKDOWN:
        return redact(_markdown(text), CODE)
    if mode == PATCH:
        return redact(_patch(text), CODE)
    config = mode == CONFIG
    text = _key_blocks(text)
    low = text.lower()
    for needles, pattern, repl in _SHAPES:
        if any(n in low for n in needles):
            text = pattern.sub(repl, text)
    if not any(w in low for w in _HINT_WORDS):
        return text
    quoted, flag = _quoted(config), _flag(config)
    out = []
    for line in text.splitlines(keepends=True):
        if _HINT.search(line):
            line = _QUOTED.sub(quoted, line)
            if "define" in line:
                line = _DEFINE.sub(_define(config), line)
            line = _FLAG.sub(flag, line)
            if config:
                line = _INLINE.sub(_inline, line)
                line = _FLOW.sub(_flow, line)
                if "${" in line:
                    line = _EXPANSION.sub(_expansion, line)
                line = _XML.sub(_xml, line)
        out.append(line)
    text = "".join(out)
    if config:
        text = _config_lines(text)
    return text
