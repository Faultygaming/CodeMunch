"""Leak corpus from the third review, run end to end through every tool.

Each case is a file holding one planted secret. MASKED: the secret must
not appear in any tool response. MISS: a known gap; the secret still
appears, and the test fails once a change masks it, so the status gets
updated. Redaction is a best-effort second layer (SECURITY.md #5); the
MISS cases are the shapes it does not claim.

Inputs are synthetic. Key-block headers and webhook hosts are assembled
at runtime so the repo holds no scanner hits.
"""
import json
import re

import pytest

from codemunch import server
from codemunch.paths import PathGuard

MASKED, MISS = "masked", "miss"
_FILL = {"{BEGIN}": "-----" + "BEGIN ", "{SLACK}": "hooks." + "slack.com"}

# (file, text with {S} for the secret, note, status)
CASES = [
    ('database.yml', 'production:\n  adapter: postgresql\n  password: {S}\n', 'yaml password', MASKED),
    ('docker-compose.yml', 'services:\n  db:\n    environment:\n      - POSTGRES_PASSWORD={S}\n', 'compose list env', MASKED),
    ('compose.yaml', 'services:\n  db:\n    environment:\n      POSTGRES_PASSWORD: {S}\n', 'compose map env', MASKED),
    ('application.properties', 'spring.datasource.username=app\nspring.datasource.password={S}\n', 'properties =', MASKED),
    ('app2.properties', 'db.password:{S}\n', 'properties colon', MASKED),
    ('app3.properties', 'db.password {S}\n', 'properties space sep', MASKED),
    ('appsettings.json', '{{"ConnectionStrings": {{"Default": "Server=db;Database=app;User Id=sa;Password={S};"}}}}\n', 'conn string mid', MASKED),
    ('appsettings.Production.json', '{{"ConnectionStrings": {{"Default": "Password={S};Server=db;Database=app"}}}}\n', 'conn string first', MASKED),
    ('web.config', '<configuration><appSettings>\n  <add key="DbPassword" value="{S}" />\n</appSettings></configuration>\n', '.NET appSettings', MISS),
    ('settings.xml', '<settings><servers><server>\n  <id>repo</id>\n  <password>{S}</password>\n</server></servers></settings>\n', 'maven xml', MASKED),
    ('Info.plist', '<dict>\n  <key>ApiToken</key>\n  <string>{S}</string>\n</dict>\n', 'plist key/string', MISS),
    ('config.ini', '[db]\nhost = db\npassword = {S}\n', 'ini', MASKED),
    ('client.cnf', '[client]\nuser=root\npassword={S}\n', 'my.cnf style', MASKED),
    ('.yarnrc', '"//registry.npmjs.org/:_authToken" "{S}"\n', 'yarnrc v1', MISS),
    ('ci/npmrc', '//registry.npmjs.org/:_authToken={S}\n', 'npmrc without dot', MASKED),
    ('rclone.conf', '[remote]\ntype = sftp\nuser = bob\npass = {S}\n', 'rclone', MASKED),
    ('pgpass.conf', 'db.example.org:5432:*:app:{S}\n', 'pgpass windows name', MASKED),
    ('Dockerfile', 'FROM alpine\nENV DB_PASSWORD={S}\n', 'Dockerfile ENV =', MASKED),
    ('legacy/Dockerfile', 'FROM alpine\nENV DB_PASSWORD {S}\n', 'Dockerfile ENV space', MASKED),
    ('build/Dockerfile', 'FROM node\nRUN echo "//registry.npmjs.org/:_authToken={S}" > .npmrc\n', 'Dockerfile npmrc echo', MASKED),
    ('Makefile', 'deploy:\n\tdocker login -u bot -p {S} registry.example.com\n', 'make docker -p', MISS),
    ('deploy.sh', '#!/bin/sh\ndocker login -u bot -p {S} registry.example.com\n', 'sh docker -p', MISS),
    ('dump.sh', '#!/bin/bash\nmysql -uroot -p{S} app < dump.sql\n', 'mysql -p glued', MISS),
    ('api.sh', '#!/bin/bash\ncurl -H "X-Api-Key: {S}" https://api.example.com/v1\n', 'curl api key header', MISS),
    ('gl.sh', '#!/bin/bash\ncurl --header "PRIVATE-TOKEN: {S}" https://gitlab.example.com/api/v4/projects\n', 'gitlab header', MISS),
    ('psql.sh', '#!/bin/bash\nPGPASSWORD={S} psql -h db -U app\n', 'env prefix cmd', MASKED),
    ('run.sh', '#!/bin/bash\ndocker run -e POSTGRES_PASSWORD={S} postgres:16\n', 'docker -e', MASKED),
    ('build.sh', '#!/bin/bash\ndocker build --build-arg NPM_TOKEN={S} .\n', 'build-arg', MASKED),
    ('k8s.sh', '#!/bin/bash\nkubectl create secret generic db --from-literal=password={S}\n', 'from-literal', MASKED),
    ('.github/workflows/ci.yml', 'jobs:\n  build:\n    env:\n      API_KEY: {S}\n', 'workflow env', MASKED),
    ('values.yaml', 'auth:\n  rootPassword: {S}\n', 'helm rootPassword', MASKED),
    ('secret.yaml', 'kind: Secret\nstringData:\n  db-pass: {S}\n', 'k8s stringData', MASKED),
    ('anchor.yaml', 'defaults:\n  password: &pw {S}\n', 'yaml anchor', MASKED),
    ('tagged.yaml', 'db:\n  password: !!str {S}\n', 'yaml tag', MASKED),
    ('folded.yaml', 'db:\n  password: >-\n    {S}\n', 'yaml folded', MASKED),
    ('nextline.yaml', 'db:\n  password:\n    {S}\n', 'yaml plain next line', MASKED),
    ('flow.yaml', 'db: {{user: app, password: {S}}}\n', 'yaml flow', MASKED),
    ('main.tf', 'resource "aws_db_instance" "db" {{\n  password = "{S}"\n}}\n', 'terraform', MASKED),
    ('pip.conf', '[global]\nindex-url = https://bob:{S}@pypi.example.com/simple\n', 'pip url', MASKED),
    ('auth2.json', '{{"auth": {{"user": "bob", "pass": "{S}"}}}}\n', 'json pass', MASKED),
    ('config.toml', '[database]\npassword = "{S}"\n', 'toml', MASKED),
    ('ml.toml', 'password = """\n{S}\n"""\n', 'toml multiline', MASKED),
    ('.cargo/config.toml', '[registries.corp]\ntoken = "{S}"\n', 'cargo registry token', MASKED),
    ('gradle.properties', 'signing.password={S}\nossrhPassword={S}\n', 'gradle props', MASKED),
    ('local.properties', 'storePassword={S}\n', 'android local.properties', MASKED),
    ('win.ini', '[db]\r\nPassword={S}\r\n', 'crlf ini', MASKED),
    ('conn.properties', 'spring.datasource.url=jdbc:mysql://db:3306/app?user=app&password={S}\n', 'jdbc query password', MASKED),
    ('upper.env.txt', 'DBPASSWORD={S}\n', 'no-separator key', MASKED),
    ('suffix.cfg', 'DB_PASSWORD_PROD={S}\n', 'suffix _PROD', MASKED),
    ('num.cfg', 'PASSWORD2={S}\n', 'digit suffix', MASKED),
    ('pw.cfg', 'DB_PW={S}\n', 'PW abbreviation', MISS),
    ('sentry.cfg', 'SENTRY_DSN=https://{S}@o12345.ingest.sentry.io/1\n', 'dsn userinfo no colon', MISS),
    ('azure.json', '{{"Storage": "DefaultEndpointsProtocol=https;AccountName=acct;AccountKey={S};EndpointSuffix=core.windows.net"}}\n', 'azure AccountKey', MASKED),
    ('notebook.ipynb', '{{"cells": [{{"source": ["api_key = \\"{S}\\"\\n"]}}]}}\n', 'ipynb escaped', MISS),
    ('netrc.example', 'machine api.example.com login bob password {S}\n', 'netrc copy', MASKED),
    ('auth_py/client.py', 'import requests\n\ndef fetch(url):\n    return requests.get(url, auth=("bob", "{S}"))\n', 'py auth tuple', MISS),
    ('cfg_py/settings.py', 'import os\nDB_PASSWORD = os.getenv("DB_PASSWORD", "{S}")\n', 'py getenv default', MISS),
    ('db_py/conn.py', 'import psycopg2\n\ndef open_db():\n    return psycopg2.connect(host="db", password="{S}")\n', 'py kwarg', MASKED),
    ('dsn_py/conn.py', 'import psycopg2\n\ndef open_db():\n    return psycopg2.connect("dbname=app user=app password={S}")\n', 'py libpq dsn', MISS),
    ('tq_py/consts.py', "PASSWORD = '''{S}'''\n", 'py triple quote', MASKED),
    ('dict_py/consts.py', 'CONFIG = {{"password": "{S}"}}\n', 'py dict', MASKED),
    ('java/Db.java', 'package db;\n\npublic class Db {{\n    void open(DataSource ds) {{\n        ds.setPassword("{S}");\n    }}\n}}\n', 'java setter', MISS),
    ('java/Props.java', 'package db;\n\npublic class Props {{\n    void fill(Properties p) {{\n        p.put("password", "{S}");\n    }}\n}}\n', 'java props.put', MISS),
    ('java/Consts.java', 'package db;\n\npublic class Consts {{\n    private static final String PASSWORD = "{S}";\n}}\n', 'java const', MASKED),
    ('kt/Api.kt', 'package api\n\nobject Api {{\n    const val TOKEN = "{S}"\n}}\n', 'kotlin const', MASKED),
    ('rs/client.rs', 'pub fn client() -> Client {{\n    Client::new("{S}")\n}}\n', 'rust ctor arg', MISS),
    ('rs/raw.rs', 'pub fn secret() -> &\'static str {{\n    let secret = r#"{S}"#;\n    secret\n}}\n', 'rust raw string', MASKED),
    ('rs/consts.rs', 'pub const API_TOKEN: &str = "{S}";\n', 'rust const', MASKED),
    ('cpp/wifi.h', '#pragma once\n#define WIFI_PASSWORD "{S}"\n', 'C define', MASKED),
    ('cpp/net.cpp', 'void connect() {{\n    std::string password{{"{S}"}};\n    login(password);\n}}\n', 'cpp brace init', MISS),
    ('cpp/ssid.c', 'const char *wifi_password = "{S}";\n', 'c pointer const', MASKED),
    ('ts/config.ts', 'export const config = {{\n  apiKey: "{S}",\n}};\n', 'ts object', MASKED),
    ('ts/fetch.ts', 'export function call() {{\n  return fetch(url, {{ headers: {{ "x-api-key": "{S}" }} }});\n}}\n', 'ts header literal', MASKED),
    ('go/db.go', 'package db\n\nfunc Open() {{\n\tsql.Open("postgres", "user=app password={S} dbname=app")\n}}\n', 'go libpq dsn', MISS),
    ('php/wp-config.php', "<?php\ndefine('DB_PASSWORD', '{S}');\n", 'php define', MASKED),
    ('cs/Store.cs', 'class Store {{\n  string conn = "DefaultEndpointsProtocol=https;AccountName=a;AccountKey={S};";\n}}\n', 'c# azure key', MASKED),
    ('ps/deploy.ps1', 'function Deploy {{\n    $sec = ConvertTo-SecureString "{S}" -AsPlainText -Force\n}}\n', 'ps securestring', MISS),
    ('ps/login.ps1', 'function Login {{\n    Connect-Thing -User bob -Password "{S}"\n}}\n', 'ps -Password', MISS),
    ('sql/init.sql', "CREATE USER app WITH PASSWORD '{S}';\n", 'sql create user', MISS),
    ('sql/grant.sql', "ALTER USER app IDENTIFIED BY '{S}';\n", 'sql identified by', MISS),
    ('lua/conf.lua', 'local M = {{}}\nfunction M.setup()\n  local password = "{S}"\nend\nreturn M\n', 'lua local', MASKED),
    ('gd/net.gd', 'extends Node\nvar api_key := "{S}"\n', 'gdscript :=', MASKED),
    ('docs/SETUP.md', '# Setup\n\n```bash\nexport API_TOKEN={S}\n```\n', 'md fenced bash', MASKED),
    ('docs/ENV.md', '# Env\n\nSet `DB_PASSWORD={S}` in the shell.\n', 'md inline code', MASKED),
    ('docs/CONF.md', '# Config\n\n```yaml\ndb:\n  password: {S}\n```\n', 'md fenced yaml', MASKED),
    ('docs/KEY.md', '# Deploy key\n\n```\n{BEGIN}OPENSSH PRIVATE KEY-----\nb3Blbn{S}\n-----END OPENSSH PRIVATE KEY-----\n```\n', 'md pem', MASKED),
    ('patches/0001-env.patch', 'From 1 Mon Sep 17 00:00:00 2001\nFrom: A <a@example.com>\nSubject: [PATCH] env\n\n---\ndiff --git a/.env b/.env\n--- a/.env\n+++ b/.env\n@@ -0,0 +1 @@\n+DB_PASSWORD={S}\n', 'patch .env', MASKED),
    ('patches/0002-yaml.patch', 'From 1 Mon Sep 17 00:00:00 2001\nFrom: A <a@example.com>\nSubject: [PATCH] yaml\n\n---\ndiff --git a/c.yml b/c.yml\n--- a/c.yml\n+++ b/c.yml\n@@ -0,0 +1,2 @@\n+db:\n+  password: {S}\n', 'patch yaml', MASKED),
    ('patches/0003-py.patch', 'From 1 Mon Sep 17 00:00:00 2001\nFrom: A <a@example.com>\nSubject: [PATCH] py\n\n---\ndiff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -0,0 +1 @@\n+password = "{S}"\n', 'patch py quoted', MASKED),
    ('deploy_key', '{BEGIN}OPENSSH PRIVATE KEY-----\nb3Blbn{S}\nAAAA\n-----END OPENSSH PRIVATE KEY-----\n', 'key file odd name', MASKED),
    ('sa.json', '{{"type": "service_account", "private_key": "{BEGIN}PRIVATE KEY-----\\nMIIE{S}\\n-----END PRIVATE KEY-----\\n"}}\n', 'gcp sa json', MASKED),
    ('hooks.py', 'URL = "https://{SLACK}/services/T000/B000/{S}"\n', 'slack webhook', MASKED),
    ('clone.sh', '#!/bin/sh\ngit clone https://oauth2:{S}@gitlab.example.com/g/r.git\n', 'git url token', MASKED),
    ('Config/.ENV.Local', 'DB_PASSWORD={S}\n', 'upper .env', MASKED),
    ('keys/ID_ED25519', 'b3Blbn{S}\n', 'upper key file', MASKED),
    ('certs/Server.KEY', 'MIIEv{S}\n', 'upper .key', MASKED),
    ('Google-Credentials.JSON', '{{"x": "{S}"}}\n', 'upper credentials json', MASKED),
    ('conf/Secrets.Yaml', 'x: {S}\n', 'upper secrets.yaml', MASKED),
    ('env', 'DB_PASSWORD={S}\n', 'bare env file', MASKED),
    ('.flaskenv', 'SECRET_KEY={S}\n', 'flaskenv', MASKED),
    ('credentials', '[default]\naws_secret_access_key = {S}\n', 'aws creds no dir', MASKED),
    ('history/.bash_history', 'mysql -uroot -p{S}\n', 'bash history', MASKED),
]


def _secret(i: int) -> str:
    return f"Qz{i:03d}xVb7Lm9Rt"


def _text(i: int, template: str) -> str:
    text = template.replace("{S}", _secret(i))
    for k, v in _FILL.items():
        text = text.replace(k, v)
    return text.replace("{{", "{").replace("}}", "}")


def _call(tool: str, **args) -> str:
    try:
        res = server._dispatch(tool, args)
    except Exception as e:  # noqa: BLE001 - mirror server._call
        res = {"error": type(e).__name__, "detail": str(e)}
    return server.render(res)


@pytest.fixture(scope="module")
def outputs(tmp_path_factory):
    """Every tool response for the corpus repo, joined."""
    root = tmp_path_factory.mktemp("leaks") / "repo"
    (root / ".git").mkdir(parents=True)
    words = set()
    for i, (rel, template, _, _) in enumerate(CASES):
        text = _text(i, template)
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        for line in text.splitlines():
            if _secret(i) in line:
                words.update(w for w in re.findall(r"[A-Za-z_]\w*", line)
                             if not w.startswith("Qz"))
        words.add(_secret(i))
    guard = server._GUARD
    server._GUARD = PathGuard([root.parent])
    try:
        r = str(root)
        outs = [_call("index_folder", path=r), _call("index_status", path=r),
                _call("get_repo_outline", repo_path=r, max_depth=10)]
        for rel, _, _, _ in CASES:
            outline = _call("get_file_outline", repo_path=r, file=rel)
            outs.append(outline)
            stack = list(json.loads(outline).get("symbols", []))
            while stack:
                sym = stack.pop()
                stack.extend(sym.get("children") or [])
                outs.append(_call("get_symbol_source", repo_path=r,
                                  symbol=sym["id"]))
                outs.append(_call("get_context_bundle", repo_path=r,
                                  symbol=sym["id"]))
        for w in sorted(words):
            outs.append(_call("find_references", repo_path=r, name=w))
            outs.append(_call("search_symbols", repo_path=r, query=w))
    finally:
        server._GUARD = guard
    return "\n".join(outs)


@pytest.mark.parametrize("i", range(len(CASES)),
                         ids=[f"{c[0]}[{c[2]}]" for c in CASES])
def test_leak_corpus(outputs, i):
    rel, _, note, status = CASES[i]
    shown = _secret(i) in outputs
    if status == MASKED:
        assert not shown, f"{rel} ({note}): secret reached a tool response"
    else:
        assert shown, f"{rel} ({note}): now masked; mark it MASKED"
