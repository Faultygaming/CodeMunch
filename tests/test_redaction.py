from codemunch.redact import redact

def test_aws_access_key_redacted():
    src = 'AWS_KEY = "AKIAIOSFODNN7EXAMPLE"'
    out = redact(src)
    assert "AKIAIOSFODNN7EXAMPLE" not in out
    assert "<REDACTED:aws_key>" in out

def test_jwt_redacted():
    jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxIn0.SflKxwRJSMeKKF2Q"
    out = redact(f'TOKEN = "{jwt}"')
    assert jwt not in out
    assert "<REDACTED:jwt>" in out

def test_private_key_block_redacted():
    src = "key = '''-----BEGIN PRIVATE KEY-----\nABCD\n-----END PRIVATE KEY-----'''"
    out = redact(src)
    assert "ABCD" not in out
    assert "<REDACTED:private_key>" in out

def test_credential_assignment_redacted():
    src = 'password = "supersecret123"'
    out = redact(src)
    assert "supersecret123" not in out
    assert "<REDACTED:credential>" in out

def test_clean_code_unchanged():
    src = "def add(x, y):\n    return x + y\n"
    assert redact(src) == src

def test_aws_secret_heuristic():
    # 40-char base64-ish in suspicious assignment context
    src = 'aws_secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"'
    out = redact(src)
    assert "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY" not in out
