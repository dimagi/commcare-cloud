from unittest.mock import Mock, patch

import pytest
from github import GithubException, RateLimitExceededException

from commcare_cloud import github


@pytest.fixture(autouse=True)
def no_token():
    with (
        patch.object(github, "get_github_credentials_no_prompt", return_value=None),
        patch.object(github, "_prompted_token", None),
    ):
        github._prompt_for_token_after_rate_limit.reset_cache()
        yield
        github._prompt_for_token_after_rate_limit.reset_cache()


def throttled():
    return GithubException(429, {"message": "temporarily being throttled"})


def request_failing_once(exc):
    """Fail the first call with exc, then return the token in use."""
    calls = []

    def request():
        calls.append(github._github_token())
        if len(calls) == 1:
            raise exc
        return calls[-1]
    return request, calls


def test_prompts_for_token_and_retries_on_429():
    request, calls = request_failing_once(throttled())
    with patch.object(github, "getpass", return_value="tok"):
        assert github.retry_with_token_if_rate_limited(request) == "tok"
    assert calls == [None, "tok"]


def test_prompts_for_token_on_403_rate_limit():
    exc = RateLimitExceededException(403, {"message": "API rate limit exceeded"})
    request, calls = request_failing_once(exc)
    with patch.object(github, "getpass", return_value="tok"):
        assert github.retry_with_token_if_rate_limited(request) == "tok"


def test_reraises_when_user_declines_token():
    request, calls = request_failing_once(throttled())
    with (
        patch.object(github, "getpass", return_value=""),
        pytest.raises(GithubException),
    ):
        github.retry_with_token_if_rate_limited(request)
    assert calls == [None]


def test_reraises_without_prompt_when_already_authenticated():
    request, calls = request_failing_once(throttled())
    getpass = Mock()
    with (
        patch.object(github, "get_github_credentials_no_prompt", return_value="tok"),
        patch.object(github, "getpass", getpass),
        pytest.raises(GithubException),
    ):
        github.retry_with_token_if_rate_limited(request)
    getpass.assert_not_called()


def test_reraises_other_errors_without_prompt():
    request, calls = request_failing_once(GithubException(404, {"message": "Not Found"}))
    getpass = Mock()
    with (
        patch.object(github, "getpass", getpass),
        pytest.raises(GithubException),
    ):
        github.retry_with_token_if_rate_limited(request)
    getpass.assert_not_called()
