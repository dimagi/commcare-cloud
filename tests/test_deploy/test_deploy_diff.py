from unittest.mock import Mock, patch

import pytest

from commcare_cloud.commands.deploy.deploy_diff import DeployDiff


@pytest.mark.parametrize("template_name", [
    "console.txt.j2",
    "email.html.j2",
    "slack.md.j2",
])
def test_render_diff_with_warnings(template_name):
    diff = DeployDiff(None, None, None, None)
    context = {
        "warnings": ["Insufficient info to get deploy diff."],
        "changelogs": {},
        "maintenance_prs": {},
    }
    with patch.object(DeployDiff, "get_diff_context", return_value=context):
        rendered = diff.render_diff(template_name)
    assert "Insufficient info to get deploy diff." in rendered


def test_diff_context_fetches_pr_info():
    def get_pr_info(pr_number):
        if pr_number == 2:
            return None  # e.g. a GitHub error
        return {"number": pr_number, "labels": []}

    diff = DeployDiff(Mock(permissions=True), "abc123", "def456", None)
    with (
        patch.object(diff, "get_changelog_context", return_value={}),
        patch.object(diff, "get_maintenance_pr_context", return_value={}),
        patch.object(diff, "_get_pr_numbers", return_value=[1, 2, 3]),
        patch.object(diff, "_get_pr_info", side_effect=get_pr_info),
    ):
        context = diff.get_diff_context()

    assert context["pr_infos"] == [
        {"number": 1, "labels": []},
        {"number": 3, "labels": []},
    ]
