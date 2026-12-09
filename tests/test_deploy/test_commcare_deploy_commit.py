from unittest.mock import MagicMock, patch

import pytest
import sh

from commcare_cloud.commands.deploy import commcare

SHA = "a" * 40


def test_private_release_avoids_github_api():
    env = MagicMock()
    env.fab_settings_config.generate_deploy_diffs = True
    env.fab_settings_config.custom_deploy_details = None
    with (
        patch.object(commcare, "DEPLOY_DIFF", None),
        patch.object(commcare, "get_deployed_version", return_value="b" * 40),
        patch.object(commcare, "get_branch_commit", return_value=SHA),
        patch.object(commcare, "github_repo", side_effect=AssertionError("GitHub API used")),
    ):
        diff = commcare._get_code_diff(env, {"commcare": "master"}, False, is_private_release=True)

    assert diff.deploy_commit == SHA


def test_full_sha_is_used_as_is():
    with patch.object(commcare, "get_branch_commit") as lookup:
        assert commcare._get_deploy_commit(None, SHA) == SHA
    lookup.assert_not_called()


def test_branch_is_resolved_over_ssh():
    with (
        patch.object(commcare, "get_branch_commit", return_value=SHA),
        patch.object(commcare, "github_repo") as github_repo,
    ):
        assert commcare._get_deploy_commit(None, "master") == SHA
    github_repo.assert_not_called()


@pytest.mark.parametrize("lookup_result", [
    {"return_value": None},  # not a branch, e.g. a short SHA
    {"side_effect": sh.ErrorReturnCode_128("git", b"", b"Permission denied")},
])
def test_falls_back_to_github_api(lookup_result):
    with (
        patch.object(commcare, "get_branch_commit", **lookup_result),
        patch.object(commcare, "github_repo") as github_repo,
    ):
        github_repo.return_value.get_commit.return_value.sha = SHA
        assert commcare._get_deploy_commit(None, "abc1234") == SHA
    github_repo.return_value.get_commit.assert_called_once_with("abc1234")
