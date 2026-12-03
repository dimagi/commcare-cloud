import os
import sys
from unittest.mock import patch

from unmagic import fixture

from commcare_cloud import ansible_lint
from commcare_cloud.ansible_lint import CONTENT_DIR, IGNORE_FILE


@fixture
def isolated_main():
    """Run main() without ansible-lint, restoring the state it changes"""
    cwd = os.getcwd()
    try:
        with (
            patch("ansiblelint.__main__._run_cli_entrypoint") as run,
            patch.object(sys, "argv", list(sys.argv)),
            patch.dict(os.environ),
            patch.dict(sys.modules),
        ):
            yield run
    finally:
        os.chdir(cwd)


@isolated_main
def test_no_args_lints_ansible_dir():
    assert lint_argv() == ["ansible-lint", CONTENT_DIR]


@isolated_main
def test_path_arg_replaces_ansible_dir():
    path = os.path.join(CONTENT_DIR, "deploy_proxy.yml")
    assert lint_argv(path) == ["ansible-lint", path]


@isolated_main
def test_option_value_that_is_a_file_is_not_a_path_arg():
    assert lint_argv("--ignore-file", IGNORE_FILE) == [
        "ansible-lint", "--ignore-file", IGNORE_FILE, CONTENT_DIR,
    ]


def lint_argv(*args):
    """Return the ansible-lint argv that main() builds from args"""
    sys.argv = ["ansible-lint-cloud", *args]
    ansible_lint.main()
    isolated_main().assert_called_once()
    return sys.argv
