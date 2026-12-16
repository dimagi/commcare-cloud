import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory as tempdir

import pytest
from ansible.constants import DEFAULT_VAULT_ID_MATCH
from ansible.parsing.vault import VaultLib, VaultSecret
from unmagic import fixture

from commcare_cloud.environment.paths import ANSIBLE_COLLECTIONS_PATH
from commcare_cloud.secret_masking import is_masked

try:
    import ansible.module_utils.secrets  # noqa: F401
    HAS_SECRET_MASKING = True
except ImportError:
    HAS_SECRET_MASKING = False

VAULT = """
secrets:
  POSTGRES_USERS:
    commcare:
      username: commcarehq
      password: Xq7rT9mLp2Vb8nKc
      role_attr_flags: LOGIN,REPLICATION
      privs:
        - privs: SELECT
          objs: ALL_IN_SCHEMA
localsettings_private:
  COUCH_USERNAME: a
  SENTRY_PROJECT_ID: 7
  EMAIL_LOGIN: hqops
  EMAIL_PASSWORD: wxyz
"""


def test_is_masked():
    users = ("secrets", "POSTGRES_USERS", "commcare")
    assert is_masked(users + ("password",), "Xq7rT9mLp2Vb8nKc")
    assert not is_masked(users + ("username",), "commcarehq")
    assert not is_masked(users + ("privs", 0, "objs"), "ALL_IN_SCHEMA")
    assert not is_masked(users + ("privs", 0, "privs"), "SELECT")


def test_is_masked_checks_leaf_key_only():
    assert is_masked(("secrets", "COUCH_USERNAME", "password"), "Xq7rT9mLp2Vb8nKc")
    assert is_masked(("secrets", "privs", 0, "token"), "Xq7rT9mLp2Vb8nKc")
    assert not is_masked(("secrets", "COUCH_USERNAME", 0), "commcarehq")


def test_is_masked_short_value():
    assert not is_masked(("localsettings_private", "EMAIL_LOGIN"), "hqops")
    assert not is_masked(("secrets", "GTM_ID"), " ab\n")
    assert is_masked(("ansible_sudo_pass",), "abc")
    assert is_masked(("secrets", "ORANGE_CAMEROON_CHANNEL_PIN"), "1234")
    assert is_masked(("secrets", "FCM_CREDS", "private_key_id"), "ab")
    assert is_masked(("secrets", "AI_TRANSLATION_API_KEYS", "openai"), "ab")


@fixture
def vault_dir():
    with tempdir() as tmp:
        path = Path(tmp)
        vault = VaultLib([(DEFAULT_VAULT_ID_MATCH, VaultSecret(b"password"))])
        (path / "vault.yml").write_bytes(vault.encrypt(VAULT))
        (path / "password").write_text("password\n")
        (path / "ansible.cfg").touch()
        yield path


@pytest.mark.skipif(not HAS_SECRET_MASKING, reason="ansible-core < 2.22")
@vault_dir
def test_vault_values_in_json_output():
    words = [
        "commcarehq",
        "LOGIN,REPLICATION",
        "SELECT",
        "ALL_IN_SCHEMA",
        "a",
        "7",
        "hqops",
    ]
    secrets = ["wxyz", "Xq7rT9mLp2Vb8nKc"]
    result = run_ansible("debug", json.dumps({"msg": " ".join(words + secrets)}))
    assert result["msg"] == " ".join(words + ["$REDACTED$"] * len(secrets))


def run_ansible(module, args):
    """Run an ad-hoc command the way commcare-cloud's ansible_json does"""
    path = vault_dir()
    env = {
        **os.environ,
        "ANSIBLE_CONFIG": str(path / "ansible.cfg"),
        "ANSIBLE_COLLECTIONS_PATH": ANSIBLE_COLLECTIONS_PATH,
        "ANSIBLE_LOAD_CALLBACK_PLUGINS": "1",
        "ANSIBLE_STDOUT_CALLBACK": "ansible.posix.json",
    }
    output = subprocess.check_output([
        sys.executable, "-m", "commcare_cloud.secret_masking",
        "ansible", "localhost", "-c", "local", "-i", "localhost,",
        "-m", module, "-a", args,
        "-e", f"@{path / 'vault.yml'}",
        f"--vault-password-file={path / 'password'}",
    ], env=env, cwd=path)
    return json.loads(output)["plays"][-1]["tasks"][-1]["hosts"]["localhost"]
