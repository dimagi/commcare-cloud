import os
from getpass import getpass
from pathlib import Path

from github import Github, GithubException, RateLimitExceededException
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
    return retry_with_token_if_rate_limited(
        lambda: Github(login_or_token=_github_token()).get_repo(repo_name)
    )


def retry_with_token_if_rate_limited(request):
    """
    Return request(), asking for a token and retrying once if GitHub
    rate-limits it while unauthenticated.

    Unauthenticated limits are per IP, so a shared control machine can
    hit them regardless of the current user's own usage. request must
    read the token afresh (e.g. via github_repo) for the retry to be
    authenticated.
    """
    try:
        return request()
    except GithubException as exc:
        if _github_token() or not _is_rate_limited(exc):
            raise
        if not _prompt_for_token_after_rate_limit():
            raise
    return request()


def _github_token():
    return get_github_credentials_no_prompt() or _prompted_token


def _is_rate_limited(exc):
    # PyGithub maps only 403 rate-limit responses to RateLimitExceededException;
    # GitHub's anonymous throttling responds with a plain 429.
    return isinstance(exc, RateLimitExceededException) or exc.status == 429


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
    _print_token_instructions()
    _prompted_token = getpass("Github token (or Enter to continue without): ") or None
    return _prompted_token


@memoized
def _prompt_for_token_after_rate_limit():
    global _prompted_token
    print(color_notice(
        "GitHub is rate-limiting unauthenticated requests from this machine. "
        "Enter a token to retry with your own rate limit. Read-only scope is "
        "sufficient. Set GITHUB_TOKEN to skip this prompt in future."
    ))
    _print_token_instructions()
    _prompted_token = getpass("Github token (or Enter to give up): ") or None
    return _prompted_token


def _print_token_instructions():
    print(color_notice(
        "Generate a token at https://github.com/settings/personal-access-tokens "
        "(scope: public_repo)."
    ))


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
