"""Run an Ansible command with secret masking that skips non-secret vault values

ansible-core 2.22 masks every string and number in an encrypted vars file,
such as vault.yml, wherever it appears in Ansible's output, including inside
other words. A vault also holds values that are not secret, such as usernames
and PostgreSQL role flags. Masking them garbles output that commcare-cloud
parses, and a very short value can mask parts of the JSON keys of a result.

This module registers only the vault values for which `is_masked()` is
true. It changes ansible-core internals, so it must be installed in the
Ansible process before any vars file is loaded:

    python -m commcare_cloud.secret_masking ansible-playbook [args...]

Values decrypted from inline `!vault` strings are still masked.
"""
import sys
from importlib.metadata import entry_points

# Leaf keys of values that are not secret
UNMASKED_KEYS = frozenset({
    "BOOKKEEPER_CONTACT_EMAILS",
    "COUCH_USERNAME",
    "MAXMIND_ACCOUNT_ID",
    "OFFBOARDING_PLATFORMS",
    "OFFBOARDING_PROTECTED_EMAILS",
    "SENTRY_PROJECT_ID",
    "SUPERVISOR_HTTP_USERNAME",

    # POSTGRES_USERS keys
    "objs",
    "privs",
    "role_attr_flags",
    "username",
})

# Shorter values are not masked unless a key in their path contains one of
# SECRET_KEY_WORDS. Masking them would garble unrelated words and JSON keys
# in the output, and the placeholder would not hide them.
MIN_MASKED_LENGTH = 6

# Case-insensitive substrings of the keys of secrets that may be short.
SECRET_KEY_WORDS = ("cred", "key", "pass", "pin", "secret", "token")

# Top-level vault key that groups secrets. It is not a secret name.
NAMESPACE_KEY = "secrets"

# ansible-core strips these characters from a value before registering it.
_STRIP_CHARS = " \t\r\n"


def is_masked(path, value):
    """Return true if the vault value at `path` is masked in Ansible output

    `path` is a sequence of the mapping keys and list indexes that lead
    from the top of the vars file to `value`, a string.
    """
    leaf_key = next((key for key in reversed(path) if isinstance(key, str)), None)
    if leaf_key in UNMASKED_KEYS:
        return False
    if path and path[0] == NAMESPACE_KEY:
        path = path[1:]
    if any(
        isinstance(key, str) and word in key.lower()
        for key in path
        for word in SECRET_KEY_WORDS
    ):
        return True  # always mask if path contains a secret key word
    return len(value.strip(_STRIP_CHARS)) >= MIN_MASKED_LENGTH


def ansible_command(command):
    """Return the command parts that run `command`, such as
    "ansible-playbook", through this module"""
    return (sys.executable, "-m", __name__, command)


def main():
    command, *args = sys.argv[1:]
    install()
    [entry_point] = entry_points(group="console_scripts", name=command)
    sys.argv = [command, *args]
    sys.exit(entry_point.load()())


def install():
    """Keep unmasked vault values out of ansible-core's secret masking

    ansible-core registers every value of an encrypted vars file while it
    parses the file. This makes DataLoader parse the file without
    registering anything, then register only the values for which
    `is_masked()` is true. Does nothing on ansible-core without secret
    masking (before 2.22).
    """
    try:
        from ansible.module_utils.secrets import register_secret
    except ImportError:
        return
    from ansible._internal._datatag._tags import SourceWasEncrypted
    from ansible._internal._yaml import _constructor
    from ansible.parsing.dataloader import DataLoader

    if _constructor.register_secret is not register_secret:
        raise RuntimeError(f"{__name__} does not support this ansible-core version")
    load_from_file = DataLoader.load_from_file

    def load_from_file_and_register(self, *args, **kwargs):
        _constructor.register_secret = _do_not_register
        try:
            data = load_from_file(self, *args, **kwargs)
        finally:
            _constructor.register_secret = register_secret
        if SourceWasEncrypted.is_tagged_on(data):
            register_secret_value((), data)
        return data

    DataLoader.load_from_file = load_from_file_and_register


def _do_not_register(value):
    return value


def register_secret_value(path, value):
    """Register the parts of a secret that `is_masked()` says to mask

    `value` is the content of an encrypted vars file, or a secret from
    another source such as the cchq_aws_secret lookup. `path` is the path
    to it, as described in `is_masked()`. Does nothing on ansible-core
    without secret masking (before 2.22).
    """
    try:
        from ansible.module_utils.secrets import register_secret
    except ImportError:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            register_secret_value(path + (key,), item)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            register_secret_value(path + (index,), item)
    elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
        if str(value).strip(_STRIP_CHARS) and is_masked(path, str(value)):
            register_secret(str(value))


if __name__ == "__main__":
    main()
