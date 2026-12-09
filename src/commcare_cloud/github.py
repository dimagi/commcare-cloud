import os
from getpass import getpass
from pathlib import Path

from github import Github
from memoized import memoized

from commcare_cloud.colors import color_notice

PROJECT_ROOT = Path(__file__).parent
GITHUB_KNOWN_HOSTS = PROJECT_ROOT / "github_known_hosts"

# Token entered at a prompt during this run, if any.
_prompted_token = None


def github_repo(repo_name, prompt_if_missing=False):
    """
    Return the PyGithub Repository for repo_name.

    The optional token authenticates API calls for a higher rate limit
    and unlocks repo permissions metadata used by the deploy diff. When
    prompt_if_missing is True and no token is found via env or config,
    ask for a token and optionally continue without authentication.
    """
    if prompt_if_missing and not _github_token():
        _prompt_for_github_token()
    return Github(login_or_token=_github_token()).get_repo(repo_name)


def _github_token():
    return get_github_credentials_no_prompt() or _prompted_token


@memoized
def get_github_credentials_no_prompt():
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        return token

    try:
        from .config import GITHUB_APIKEY
        return GITHUB_APIKEY
    except ImportError:
        pass

    try:
        from .fab.config import GITHUB_APIKEY
    except ImportError:
        return None

    if GITHUB_APIKEY:
        _warn_legacy_location()
    return GITHUB_APIKEY


@memoized
def _prompt_for_github_token():
    global _prompted_token
    print(color_notice(
        "GitHub token not found. A token is recommended so the deploy diff "
        "can show PR details (titles, labels, authors). Read-only scope is "
        "sufficient — no write permissions needed."
    ))
    print(color_notice(
        "Generate a token at https://github.com/settings/personal-access-tokens "
        "(scope: public_repo)."
    ))
    _prompted_token = getpass("Github token (or Enter to continue without): ") or None
    return _prompted_token


@memoized
def _warn_legacy_location():
    print(color_notice("[Deprecation Warning] Config file has moved."))
    print(color_notice(
        f"New location is {PROJECT_ROOT}/config.py or else use the "
        f"'GITHUB_TOKEN' environment variable."
    ))
    print(color_notice("\nYou can move the config to the new location as follows:"))
    print(color_notice(
        f"    $ mv {PROJECT_ROOT}/fab/config.py {PROJECT_ROOT}/config.py\n"
    ))
