"""Credential files are not indexed; credential values are redacted.

Every text file is indexed, so both the skip list and the redaction
patterns have to cover config formats, not only code. Token-like
values are assembled at runtime so the repo holds no scanner hits.
"""
import json

import pytest

from codemunch import server
from codemunch.indexer import Indexer
from codemunch.paths import FileFilter, PathGuard
from codemunch.query import Query
from codemunch.redact import CODE, CONFIG, redact

FAKE = "hunter2" + "hunter2"  # synthetic password
GH = "gh" + "p_" + "A1b2C3d4" * 5
NPM = "np" + "m_" + "Z9y8X7w6" * 5
SLACK = "xo" + "xb-" + "1234567890-abcdefghij"


@pytest.mark.parametrize("rel", [
    ".netrc", "_netrc", ".npmrc", ".pypirc", ".pgpass", ".git-credentials",
    ".htpasswd", ".dockercfg", ".docker/config.json", "home/.docker/config.json",
    ".kube/config", "kubeconfig", "prod.kubeconfig", ".gnupg/pubring.kbx",
    ".cargo/credentials.toml", ".vault-token", "terraform.tfstate",
    "terraform.tfstate.backup", "prod.tfvars", "gcp-credentials.json",
    "credentials.json", "client_secret_123.json", "service-account-ci.json",
    "secrets.toml", "secrets.ini", "secrets.env", "app.secret", "release.keystore", "upload.jks",
    "keystore.properties", "AuthKey_ABC.p8", "server.ppk", "vault.kdbx",
    "client.ovpn", "wg0.conf", "etc/wireguard/home.conf", ".my.cnf", ".s3cfg",
    "netrc.example", "ci/deploy.netrc", "pgpass.conf", ".bash_history",
    "logs/.psql_history", ".zhistory", ".zsh_history", ".histfile",
    ".local/share/fish/fish_history",
    "AppData/Roaming/Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt",
    ".python_history", ".node_repl_history", ".mysql_history", ".sqlite_history",
    ".Rhistory", ".lesshst", ".viminfo", "_viminfo",
    ".bash_history.bak", ".zsh_history~", ".bash_history-01234.tmp",
    "zsh_history", "bash_history", "old/zsh_history.bak",
    ".config/zsh/history", ".local/state/bash/history",
    ".local/share/fish/fish_history.bak",
    ".ZHISTORY", "Fish_History", "consolehost_HISTORY.TXT", ".Python_History",
    ".envrc", "prod.env", "config/app.env", ".env.local", "keys/private.asc",
    "backup.pgp", "htpasswd", "auth.json", "vault.kdbx", "release.keystore",
    "upload.jks", "id_ed25519_sk",
    # Upper case: the same file on macOS and Windows.
    ".ENV", "ID_RSA", "certs/SERVER.KEY", "Server.PEM", ".NETRC",
    "Credentials.json", "Secrets.YAML", "Prod.Env", ".SSH/config",
    ".GNUPG/pubring.kbx", "KEYS/PRIVATE.ASC",
])
def test_credential_files_are_skipped(tmp_path, rel):
    assert FileFilter(tmp_path).skip_file(rel)


@pytest.mark.parametrize("rel", [
    "src/credentials.py", "src/secrets.py", "web/secrets.ts", "docs/secrets.md",
    "docs/tokens.md", "config.yaml", "settings.toml",
    "app.conf", "Keystore.kt", "src/environment.py", "docs/env.md",
    "src/Envelope.kt", "src/auth.py", "assets/ascii.txt",
    "src/history.py", "docs/history.md", "HISTORY.md", "src/shell_history.rs",
    "order_history/models.py", "src/history/index.ts", "zsh/history.md",
])
def test_ordinary_files_are_kept(tmp_path, rel):
    assert not FileFilter(tmp_path).skip_file(rel)


def test_credential_files_never_reach_references(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".netrc").write_text(
        f"machine host.example login user password {FAKE}\n")
    (tmp_path / ".npmrc").write_text(
        f"//registry.example.org/:_authToken={NPM}\n")
    (tmp_path / ".git-credentials").write_text(
        f"https://user:{GH}@git.example.org\n")
    Indexer(tmp_path).reindex()
    q = Query(tmp_path)
    for word in ("password", "_authToken", "user"):
        assert q.find_references(word) == []


@pytest.mark.parametrize("rel", ["order_history", "app/zsh", "bash"])
def test_history_patterns_keep_directories(tmp_path, rel):
    assert not FileFilter(tmp_path).skip_dir(rel)


def test_histories_never_reach_references(tmp_path):
    (tmp_path / ".git").mkdir()
    for rel in (".zhistory", ".histfile", "fish/fish_history",
                "PSReadLine/ConsoleHost_history.txt", ".python_history",
                ".zsh_history~", ".bash_history.bak", ".config/zsh/history"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(f"mysql -uroot -p{FAKE}\n")
    (tmp_path / "run.sh").write_text("mysql -uroot\n")
    Indexer(tmp_path).reindex()
    assert [r["file"] for r in Query(tmp_path).find_references("mysql")] == ["run.sh"]


@pytest.mark.parametrize("src, secret", [
    (f"db:\n  password: {FAKE}\n", FAKE),
    (f"[database]\npassword = {FAKE}\n", FAKE),
    (f"[client]\npasswd={FAKE}\n", FAKE),
    (f"export API_TOKEN=abcdefgh12345678\n", "abcdefgh12345678"),
    (f"DB_PASSWORD={FAKE}\n", FAKE),
    (f"CLIENT_SECRET={FAKE}\n", FAKE),
    (f"aws_access_key_id = ABCDEF1234567890\n", "ABCDEF1234567890"),
    ("PrivateKey = yAnz5TF+lXXJte14tji3zlMNq+hd2rYUIgJBgB3fBmk=\n",
     "yAnz5TF+lXXJte14tji3zlMNq+hd2rYUIgJBgB3fBmk="),
    (f'{{"password": "{FAKE}"}}', FAKE),
    (f"token: '{FAKE}'", FAKE),
    (f"//registry.example.org/:_authToken={NPM}", NPM),
    (f"url = https://user:{FAKE}@db.example.org/app", FAKE),
    (f"postgres://admin:{FAKE}@localhost:5432/app", FAKE),
    ("Authorization: Bearer abc.DEF-123_xyz", "abc.DEF-123_xyz"),
    ('curl -H "Authorization: token abcdef0123456789"', "abcdef0123456789"),
    (f"remote = {GH}", GH),
    (f"value={NPM}", NPM),
    (f"SLACK={SLACK}", SLACK),
    ("DB_PASSWORD=P@ssw0rd2024\n", "P@ssw0rd2024"),
    ("password: pa$$word123\n", "pa$$word123"),
    ("password: correcthorsebattery\n", "correcthorsebattery"),
    ("API_KEY=(abc)def123456\n", "(abc)def123456"),
])
def test_credentials_are_redacted(src, secret):
    assert secret not in redact(src, CONFIG)


@pytest.mark.parametrize("src", [
    "token = self.next_token()\n",
    "def login(password: str) -> bool:\n",
    "KEY=${OTHER_VAR}\n",
    "secret = settings.SECRET_KEY\n",
    "max_tokens: 4096\n",
    'password = os.environ["DB_PASSWORD"]\n',
    "tokens = tokenize(source)\n",
    "SECRET_KEY: Optional[str] = None\n",
    'curl -H "Authorization: Bearer $TOKEN" https://api.example.org\n',
    "git clone https://git.example.org/team/app.git\n",
    "password_reset_url: /account/reset\n",
    "password: SecretStr = Field(default=None)\n",
    "token: ${{ secrets.DEPLOY_TOKEN }}\n",
    "password=%(db_password)s\n",
    "api_key = <your-api-key>\n",
    "token = tokens[index + 1]\n",
])
def test_code_and_references_are_not_redacted(src):
    assert redact(src, CODE) == src


def test_server_responses_redact_config_values(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    (tmp_path / "env.sh").write_text(
        "export API_TOKEN=abcdefgh12345678\n")
    (tmp_path / "conf").mkdir()
    (tmp_path / "conf" / "db.yaml").write_text(
        f"db:\n  host: localhost\n  password: {FAKE}\n")
    monkeypatch.setattr(server, "_GUARD", PathGuard([tmp_path]))

    def call(tool, **args):
        return server.render(server._dispatch(
            tool, {"repo_path": str(tmp_path), **args}))

    outputs = [
        call("search_symbols", query="token"),
        call("get_file_outline", file="env.sh"),
        call("get_symbol_source", symbol="conf/db.yaml::db"),
        call("find_references", name="password"),
    ]
    assert "API_TOKEN" in outputs[0]
    assert "localhost" in outputs[2]
    for out in outputs:
        json.loads(out)
        assert "abcdefgh12345678" not in out
        assert FAKE not in out


@pytest.mark.parametrize("rel", [".ENV", "ID_RSA", ".GIT/config", ".Ssh/id_ed25519"])
def test_index_rows_in_other_case_are_not_read(tmp_path, rel):
    """On macOS and Windows a planted `.ENV` row opens the user's `.env`."""
    (tmp_path / ".git").mkdir()
    target = tmp_path / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"DB_PASSWORD={FAKE}\n")
    assert Indexer(tmp_path).lstat_checked(rel) is None
