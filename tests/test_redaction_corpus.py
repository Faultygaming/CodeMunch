"""Redaction corpora: leaks that must be masked, ordinary text that must
come back unchanged, and inputs that must not make a pattern slow.

Token-shaped values are assembled at runtime so the repo holds no
scanner hits.
"""
import json
import time

import pytest

from codemunch import server
from codemunch.paths import PathGuard
from codemunch.redact import CODE, CONFIG, MARKDOWN, PATCH, mode_for, redact

PW = "hunter2" + "hunter2"
SHORT = "hunt" + "er2"
STRIPE = "sk_" + "live_" + "51Habcdefghijklmnopqrstuv"
HF = "hf" + "_" + "AbCdEfGhIjKlMnOpQrStUvWxYz012345"
GH = "gh" + "p_" + "A1b2C3d4" * 5
GLPAT = "glp" + "at-" + "abcdefghij0123456789"
SLACK = "xo" + "xp-" + "1234567890-abcdefghij"
GOOGLE = "AI" + "za" + "SyA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q"
AWS = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
JWT = "ey" + "JhbGciOiJIUzI1NiJ9.ey" + "JzdWIiOiIxIn0.c2lnbmF0dXJl"
PEM_BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"
HEX = "0123456789abcdef" * 2

# (mode, text, secret). Cases from the second review: each came back
# verbatim before this change.
LEAKS = [
    (CONFIG, f"export SERVICE_PASS={PW}\n", PW),
    (CONFIG, f"DB_PASS={PW}\n", PW),
    (CONFIG, f"SMTP_PASS={PW}\nREDIS_PASS={PW}\n", PW),
    (CONFIG, f"pass: {PW}\n", PW),
    (CONFIG, f"PASSWORD := {PW}\n", PW),
    (CONFIG, f"PASSWORD ?= {PW}\n", PW),
    (CONFIG, f"PASSWORD += {PW}\n", PW),
    (CODE, f'password := "{PW}"\n', PW),
    (CODE, f'os.environ["API_TOKEN"] = "{PW}"\n', PW),
    (CODE, f'config["password"] = "{PW}"\n', PW),
    (CODE, f"config['password'] = '{PW}'\n", PW),
    (CONFIG, f"  REDIS_URL: redis://:{PW}@cache:6379/0\n", PW),
    (CODE, f"redis://:{PW}@cache:6379/0", PW),
    (CODE, f"postgres://app:p@ss{PW}@db.example.org/app", PW),
    (CODE, "-----BEGIN PGP PRIVATE KEY BLOCK-----\n\n" + PEM_BODY
     + "\n-----END PGP PRIVATE KEY BLOCK-----\n", PEM_BODY),
    (CODE, "-----BEGIN OPENSSH PRIVATE KEY-----\n" + PEM_BODY + "\n", PEM_BODY),
    (CONFIG, f'{{"password": "{SHORT}"}}', SHORT),
    (CONFIG, f'{{"http-basic": {{"repo.example.org": '
     f'{{"username": "u", "password": "{SHORT}"}}}}}}', SHORT),
    (CODE, f'password = "{SHORT}"\n', SHORT),
    (CONFIG, f"requirepass {PW}\n", PW),
    (CONFIG, f"masterauth {PW}\n", PW),
    (CODE, f"stripe = {STRIPE}\n", STRIPE),
    (CODE, f"HF={HF}\n", HF),
    (CODE, f"remote = {GH}\n", GH),
    (CODE, f"GITLAB={GLPAT}\n", GLPAT),
    (CODE, f"SLACK={SLACK}\n", SLACK),
    (CODE, f"maps = {GOOGLE}\n", GOOGLE),
    (CODE, f"id = {AWS}\n", AWS),
    (CODE, f"cookie = {JWT}\n", JWT),
    (CONFIG, f"ENCRYPTION_KEY={HEX}\n", HEX),
    (CONFIG, f"SIGNING_KEY={HEX}\n", HEX),
    (CODE, f'SIGNING_KEY = "{HEX}"\n', HEX),
    (CONFIG, f"SECRET_KEY_BASE={HEX}\n", HEX),
    (CODE, f"curl -u admin:{PW} https://api.example.org\n", PW),
    (CODE, f"mysql --password {PW} app\n", PW),
    (CODE, f"mysql --password={PW} app\n", PW),
    (CODE, f'curl -H "Authorization: Bearer {PW}" https://api.example.org', PW),
    (CODE, f"Authorization: Basic {PW}", PW),
    (CODE, f"headers: Bearer {HEX}", HEX),
    (CONFIG, f"db.password={PW}\n", PW),
    (CONFIG, f"app.db-token = {PW}\n", PW),
    (CONFIG, f"DB_PASSWORD=CorrectHorse\n", "CorrectHorse"),
    (CONFIG, f"auth: {PW}\n", PW),
    (CONFIG, f"key: {PW}\n", PW),
    (CONFIG, f"ENV API_TOKEN={PW}\n", PW),
    (CONFIG, f"- DB_PASSWORD={PW}\n", PW),
    (CONFIG, f"db: {{user: app, password: {PW}}}\n", PW),
    (CONFIG, f"<password>{PW}</password>\n", PW),
    (CONFIG, f"token: |\n  {PW}\n  {PW}\nnext: 1\n", PW),
    (CONFIG, f"aws_access_key_id = {HEX}\n", HEX),
    (CODE, f'val password: String = "{PW}"\n', PW),
    (CODE, f'const API_TOKEN: &str = "{PW}";\n', PW),
    (CODE, f'$password = "{PW}"\n', PW),
    (CODE, f'connect(password="{PW}")\n', PW),
    (CODE, f'"{"a" * 180}","password":"Zq8{PW}"', PW),
    (CODE, f'conn = "Server=db;User Id=sa;Password={PW};"', PW),
    (CODE, f"sshpass -p {PW} ssh host", PW),
    (CODE, "https://hooks.slack.com/services/T0000/B0000/" + PW, PW),
    (CONFIG, f"credentials: {PW}\n", PW),
    # Third review: run-together names and suffixes.
    (CONFIG, f"PGPASSWORD={PW}\n", PW),
    (CONFIG, f"export GITHUBTOKEN={PW}\n", PW),
    (CONFIG, f"DB_PASSWORD_PROD={PW}\n", PW),
    (CONFIG, f"API_KEY_V2={PW}\n", PW),
    (CONFIG, f"GITHUB_TOKEN_RO={PW}\n", PW),
    (CONFIG, f"PASSWORD2={PW}\n", PW),
    (CODE, f'DB_PASSWORD_PROD = "{PW}"\n', PW),
    # Third review: config forms.
    (CONFIG, f"docker run -e POSTGRES_PASSWORD={PW} pg\n", PW),
    (CONFIG, f"PGPASSWORD={PW} psql -h db\n", PW),
    (CONFIG, f"kubectl create secret generic db --from-literal=password={PW}\n", PW),
    (CONFIG, f'RUN echo "//registry.example.org/:_authToken={PW}" > .npmrc\n', PW),
    (CONFIG, f"ENV DB_PASSWORD {PW}\n", PW),
    (CONFIG, f"db.password {PW}\n", PW),
    (CONFIG, f"password: &pw {PW}\n", PW),
    (CONFIG, f"password: !!str {PW}\n", PW),
    (CONFIG, f"db:\n  password:\n    {PW}\n", PW),
    (CONFIG, f'password = """\n{PW}\n"""\n', PW),
    (CONFIG, f'password = """{PW}"""\n', PW),
    # Third review: source literal forms.
    (CODE, f"PASSWORD = '''{PW}'''\n", PW),
    (CODE, f'PASSWORD = """{PW}"""\n', PW),
    (CODE, f'let secret = r#"{PW}"#;\n', PW),
    (CODE, f'#define WIFI_PASSWORD "{PW}"\n', PW),
    (CODE, f"define('DB_PASSWORD', '{PW}');\n", PW),
    (CODE, f'conn = "Password={PW};Server=db"\n', PW),
    (CODE, f's = "AccountName=a;AccountKey={PW};"\n', PW),
    (CODE, f'url = "jdbc:mysql://db/app?user=app&password={PW}"\n', PW),
    # Dashed values that are still secrets.
    (CONFIG, "MAILGUN_API_KEY=key-3ax6xnjp29jd6fds4gc373sg\n", "3ax6xnjp29"),
    (CODE, 'SECRET_KEY = "abc-123-def"\n', "abc-123-def"),
    (CONFIG, "SECRET_KEY=abc-123-def\n", "abc-123-def"),
    # A shell default is a value.
    (CONFIG, f'TOKEN="${{TOKEN:-{PW}}}"\n', PW),
    (CONFIG, f"export DB_PASSWORD=${{DB_PASSWORD:={PW}}}\n", PW),
]


@pytest.mark.parametrize("mode, text, secret", LEAKS)
def test_leaks_are_masked(mode, text, secret):
    out = redact(text, mode)
    assert secret not in out
    assert "<REDACTED:" in out


# Ordinary code in every language CodeMunch reads: signatures, typed
# fields, token-handling parsers. Code mode must return it unchanged.
CODE_CORPUS = {
    "rust": """\
pub struct Lexer<'a> {
    tokens: Vec<Token>,
    secret: Arc<Secret>,
    password_hash: String,
    src: &'a str,
}

impl<'a> Lexer<'a> {
    pub fn new(tokens: Vec<Token>, secret: Arc<Secret>) -> Self {
        let token = self.next_token();
        let key = format!("{}:{}", self.kind, token.text);
        match token.kind {
            TokenKind::Ident => "identifier",
            _ => "other",
        }
    }
    fn auth(&self, token: &Token, password: &str) -> Result<Session, Error> {
        if token.kind == "keyword" { return Err(Error::new("bad token")); }
        let render_pass = "shadow_map";
        Ok(Session::default())
    }
}
""",
    "kotlin": """\
class Auth(private val tokenizer: Tokenizer, val secretName: String) {
    private val tokens: MutableList<Token> = mutableListOf()
    fun login(user: String, password: CharArray): Boolean {
        val token = tokenizer.next()
        val key = "user:" + user
        return token.type == "word"
    }
}
""",
    "typescript": """\
export function connect(token: string, passwordHash: string): Session {
  const tokens: Token[] = tokenize(source);
  let token = undefined;
  const key = "settings";
  return <Row key="item" password={password} type="password" />;
}
interface Credentials { token?: string; secret: Secret; auth: "none" | "basic" }
const tokenUrl = new URL(base);
""",
    "java": """\
public final class TokenStream {
    private final List<Token> tokens;
    private final String secretName;
    private static final String TOKEN_HEADER = "X-Request-Id";
    public TokenStream(List<Token> tokens, char[] password) {
        this.tokens = tokens;
        if (token.equals("if")) { return; }
    }
}
""",
    "python": """\
def login(password: str, token: Token | None = None) -> bool:
    tokens = tokenize(source)
    token = tokens[index + 1]
    token = self.next_token()
    self.tokenizer = tokenizer
    password_field: str = "password"
    secret = settings.SECRET_KEY
    password = os.environ["DB_PASSWORD"]
    token_type = "string"
    if token == "def":
        return False
    return check(password=password, token=token)

pad_token = "[PAD]"
""",
    "cpp": """\
struct Session {
    std::vector<Token> tokens;
    std::string secret_name;
    const char* pass = "gbuffer";
    Token next_token(const std::string& password, int key);
};
""",
    "lua": """\
local function auth(token, password)
  local tokens = {}
  local key = "cache:" .. token.text
  return tokens[1]
end
""",
    "gdscript": """\
var tokens: Array[Token] = []
var secret: Secret
func login(password: String, token: Token) -> bool:
    return token.kind == "word"
""",
    "powershell": """\
function Get-Session([string]$Token, [securestring]$Password) {
    $tokens = Split-Tokens $Source
    $key = "cache"
}
""",
    "markdown": """\
# Login

`login(password: str) -> bool` checks the password against the hash.
The `tokens: Vec<Token>` field holds the lexer output.
Pass `--token TOKEN` or set `API_TOKEN` in your environment.
Use `--password <password>` on the command line.
""",
    "labels": """\
const val EXTRA_SECRET = "extra.secret"
#define PASSWORD_MAX 64
#define TOKEN_HEADER "x-auth-token"
password = ""
return <Row key="item" password={password} type="password" />;
const label = { password: "Enter your password", token: "Access token" };
headers["x-api-key"] = apiKey;
q = "password=%s" % pw
url = f"{base}?user={user}&password={password}"
curl "$API?user=$U&password=$P"
""",
}


@pytest.mark.parametrize("lang", sorted(CODE_CORPUS))
def test_code_corpus_is_unchanged(lang):
    text = CODE_CORPUS[lang]
    assert redact(text, CODE) == text


def test_markdown_corpus_is_unchanged_in_markdown_mode():
    text = CODE_CORPUS["markdown"]
    assert redact(text, MARKDOWN) == text


FENCE = "`" * 3
MD_PATCH = [
    (MARKDOWN, f"# Setup\n\n{FENCE}bash\nexport API_TOKEN={PW}\n{FENCE}\n", True),
    (MARKDOWN, f"# Conf\n\n{FENCE}yaml\ndb:\n  password: {PW}\n{FENCE}\n", True),
    (MARKDOWN, f"Set `DB_PASSWORD={PW}` in the shell.\n", True),
    (MARKDOWN, f"~~~env\nSECRET_KEY={PW}\n~~~\n", True),
    # Code blocks stay in code mode: only quoted literals count.
    (MARKDOWN, f"{FENCE}rust\nlet token = {PW};\n{FENCE}\n", False),
    (MARKDOWN, f"{FENCE}\npassword: {PW}\n{FENCE}\n", False),
    (PATCH, "diff --git a/.env b/.env\n--- a/.env\n+++ b/.env\n"
            f"@@ -0,0 +1,2 @@\n+DB_PASSWORD={PW}\n+DEBUG=1\n", True),
    (PATCH, "diff --git a/c.yml b/c.yml\n--- a/c.yml\n+++ b/c.yml\n"
            f"@@ -1,2 +1,2 @@\n db:\n-  password: old\n+  password: {PW}\n", True),
    (PATCH, "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n"
            f"@@ -0,0 +1 @@\n+password = \"{PW}\"\n", True),
    (PATCH, "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n"
            f"@@ -0,0 +1 @@\n+token = {PW}\n", False),
    # A language the index doesn't parse is still code by extension.
    (PATCH, "diff --git a/main.go b/main.go\n--- a/main.go\n+++ b/main.go\n"
            f"@@ -0,0 +1 @@\n+token = {PW}\n", False),
    (PATCH, "diff --git a/a.py b/a.py\n--- a/a.py\n+++ /dev/null\n"
            f"@@ -1 +0,0 @@\n-token = {PW}\n", False),
]


@pytest.mark.parametrize("mode, text, masked", MD_PATCH)
def test_markdown_and_patch_regions(mode, text, masked):
    out = redact(text, mode)
    assert (PW not in out) == masked
    assert out.count("\n") == text.count("\n")
    assert redact(out, mode) == out


# Config files whose keys contain credential words but whose values are
# not secrets: references, placeholders, booleans, names, URLs.
CONFIG_CORPUS = """\
max_tokens: 4096
token_ttl: 3600
secretName: tls-cert
tokenUrl: https://auth.example.org/token
private: true
key: app.kubernetes.io/name
password_file: /run/secrets/db
password_reset_url: /account/reset
token: ${{ secrets.DEPLOY_TOKEN }}
API_KEY: ${API_KEY}
password: "{{ vault_db_password }}"
password=%(db_password)s
api_key = <your-api-key>
DB_PASSWORD=$(cat /run/secrets/db)
secret: ~
token: null
auth: false
password:
  min_length: 12
  # rotated monthly
secretKeyRef: {name: db, key: password}
export TOKEN_FILE=/etc/app/token
local token="$1"
for token in "$@"; do
if [ "$PASSWORD" != "" ]; then
url = https://git.example.org/team/app.git
<passwordPolicy>strict</passwordPolicy>
existingSecret: db-creds
adminPasswordKey: admin-password
  - key: dedicated
key: npm-cache-v1
auth = ldap
auth=ssh
PASS="\\033[32mPASS\\033[0m"
"forgot_password": "Forgot your password?",
<add key="PasswordMinLength" value="12" />
bypass: true
MasterUserPassword: !Ref DbPassword
password: !secret mqtt_password
secretArn: !GetAtt Secret.Arn
Password:
    Use the one from the team vault, not your own.
test-pass:
\t@echo pass
password: *default_pw
Run `make` and set the token in the dashboard.
"jsonwebtoken": "^9.0.2",
"@octokit/auth-token": "~5.1.1",
csrf-token = "1.0.0-rc.2"
jsonwebtoken = "9.3.0"
google-auth = ">=2.29"
oauth-token = "*"
API_TOKEN="${API_TOKEN:-}"
: "${API_KEY:?set API_KEY}"
id-token: write
password_auth: disabled
"""


def test_config_corpus_is_unchanged():
    assert redact(CONFIG_CORPUS, CONFIG) == CONFIG_CORPUS


ALL_TEXT = ([(m, t) for m, t, _ in LEAKS]
            + [(CODE, t) for t in CODE_CORPUS.values()]
            + [(CONFIG, CONFIG_CORPUS)])


@pytest.mark.parametrize("mode, text", ALL_TEXT)
def test_newlines_kept_and_second_pass_is_a_no_op(mode, text):
    once = redact(text, mode)
    assert once.count("\n") == text.count("\n")
    assert redact(once, mode) == once
    assert redact(once, CODE) == once


@pytest.mark.parametrize("language, path, mode", [
    ("rust", "src/lib.rs", CODE), ("markdown", "README.md", MARKDOWN),
    ("patch", "0001-x.patch", PATCH), ("yaml", "ci.yml", CONFIG),
    ("toml", "Cargo.toml", CONFIG), ("make", "Makefile", CONFIG),
    ("shell", "run.sh", CONFIG), ("text", "app.json", CONFIG),
    ("text", "db.properties", CONFIG), ("text", "redis.conf", CONFIG),
    ("text", "main.go", CODE), ("text", "App.PHP", CODE),
])
def test_mode_for(language, path, mode):
    assert mode_for(language, path) == mode


MIB = 1 << 20


def _fill(unit: str) -> str:
    return (unit * (MIB // len(unit) + 1))[:MIB]


ADVERSARIAL = {
    "begin lines": _fill("-----BEGIN RSA PRIVATE KEY-----\n"),
    "begin run": _fill("-----BEGIN PRIVATE KEY-----"),
    "jwt prefix": _fill("eyJ"),
    "url scheme": _fill("a."),
    "url long user": "a://" + _fill("x"),
    "url separators": _fill("a://:"),
    "url at signs": "a://" + _fill(":@"),
    "assignments": _fill("password="),
    "assignment lines": _fill("password=\n"),
    "unclosed quote": '"password":"' + _fill("a"),
    "quotes": _fill('"password":"'),
    "escapes": 'token = "' + _fill("\\\\"),
    "bearer": _fill("Bearer "),
    "authorization": _fill("Authorization: Bearer "),
    "spaces in value": "password: a" + " " * MIB + "b",
    "flags": _fill("--token "),
    "user flags": _fill("-u a:"),
    "token prefixes": _fill("sk-"),
    "xml": _fill("<password>x"),
    "flow": "{" + _fill("password: b,"),
    "type annotation": "token" + _fill(": a"),
    "block scalar": "token: |\n" + _fill("  x\n"),
    "connection strings": _fill(";password="),
    "webhooks": _fill("hooks.slack.com/services/"),
    "inline assignments": _fill(" password="),
    "yaml properties": "password: " + _fill("&a "),
    "multi-line string": 'password = """\n' + _fill("x\n"),
    "next-line scalar": "password:\n" + _fill("  x\n"),
    "triple quotes": _fill("password = '''"),
    "defines": _fill('#define PASSWORD "'),
    "php defines": _fill("define('PASSWORD', "),
    "query passwords": _fill("?password="),
    "quoted connection strings": _fill('="Password='),
    "fences": _fill("```bash\n"),
    "open fence": "```env\n" + _fill("password=x\n"),
    "spans": _fill("`TOKEN=a"),
    "hunks": "diff --git a/.env b/.env\n@@ -1 +1 @@\n" + _fill("+password=x\n"),
    "diff headers": _fill("diff --git a/x b/.env\n"),
    "expansions": _fill("${PASSWORD:-"),
}


# Linear work of the same size: every line holds a hint word.
BASELINE = _fill("the token key, pass\n")


def _elapsed(text: str, mode: str) -> float:
    t0 = time.perf_counter()
    redact(text, mode)
    return time.perf_counter() - t0


@pytest.mark.parametrize("name", sorted(ADVERSARIAL))
def test_adversarial_input_is_fast(name):
    # Catastrophic backtracking on 1 MiB takes minutes. The slowest case
    # takes about 0.4 s on a desktop, 2.5x the baseline. A slow or shared
    # runner can pass 1 s, so a case over it is timed again and compared
    # with the baseline timed now, in the same process.
    text = ADVERSARIAL[name]
    regions = name in ("fences", "open fence", "spans", "hunks", "diff headers")
    for mode in (CODE, CONFIG, MARKDOWN, PATCH) if regions else (CODE, CONFIG):
        took = _elapsed(text, mode)
        if took < 1.0:
            continue
        took = min(took, _elapsed(text, mode))
        base = _elapsed(BASELINE, mode)
        assert took < 20 * base, (name, mode, took, base)


def test_tools_mask_leaks_and_keep_code(tmp_path, monkeypatch):
    """The review's leaks through every tool that returns file text."""
    (tmp_path / ".git").mkdir()
    files = {
        "deploy/app.yml": f"db:\n  password: {PW}\n  pass: {PW}\n",
        "Makefile": f"PASSWORD := {PW}\nbuild:\n\techo $(PASSWORD)\n",
        "settings.py": f'import os\nos.environ["API_TOKEN"] = "{PW}"\n'
                       "def load(token: str) -> None:\n    pass\n",
        "app.json": '{"pad":"' + "a" * 180 + f'","password":"Zq8{PW}"}}\n',
        "keys/notes.md": "# Keys\n\n-----BEGIN PGP PRIVATE KEY BLOCK-----\n\n"
                         f"{PEM_BODY}\n-----END PGP PRIVATE KEY BLOCK-----\n",
        "src/lexer.rs": CODE_CORPUS["rust"],
        "src/Auth.kt": CODE_CORPUS["kotlin"],
        "src/connect.ts": CODE_CORPUS["typescript"],
    }
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    monkeypatch.setattr(server, "_GUARD", PathGuard([tmp_path]))

    def call(tool, **args):
        out = server.render(server._dispatch(
            tool, {"repo_path": str(tmp_path), **args}))
        json.loads(out)
        return out

    outputs = [
        call("find_references", name="password"),
        call("find_references", name="PASSWORD"),
        call("find_references", name="API_TOKEN"),
        call("find_references", name=PEM_BODY),
        call("search_symbols", query="password"),
        call("get_symbol_source", symbol="deploy/app.yml::db"),
        call("get_symbol_source", symbol="keys/notes.md::Keys"),
        call("get_context_bundle", symbol="load"),
        call("get_file_outline", file="Makefile"),
    ]
    for out in outputs:
        assert PW not in out and PEM_BODY not in out, out
    # A search can't confirm a masked value.
    assert call("find_references", name=PW) == "[]"
    assert call("find_references", name=PEM_BODY) == "[]"
    rust = json.loads(call("get_symbol_source", symbol="src/lexer.rs::Lexer"))
    assert "tokens: Vec<Token>," in rust["source"]
    assert "secret: Arc<Secret>," in rust["source"]
    fn = json.loads(call("search_symbols", query="new", language="rust"))
    assert any("tokens: Vec<Token>, secret: Arc<Secret>" in r["signature"]
               for r in fn)
    kt = json.loads(call("get_symbol_source", symbol="src/Auth.kt::Auth"))
    assert kt["source"] == CODE_CORPUS["kotlin"].rstrip("\n")


def test_render_masks_dict_keys():
    # get_repo_outline keys subdirectories by name.
    out = server.render({"tree": {GH: {"files": ["a.py"]}}})
    assert GH not in out
    assert "<REDACTED:token>" in out
