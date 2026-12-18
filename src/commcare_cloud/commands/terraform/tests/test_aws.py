import os
import subprocess
from unittest.mock import patch

import pytest
from unmagic import fixture

from commcare_cloud.commands.terraform.aws import _get_caller_identity

capfd = fixture("capfd")
tmp_path = fixture("tmp_path")


@fixture
def fake_aws_dir():
    path = tmp_path()
    with patch.dict("os.environ", PATH=f"{path}{os.pathsep}{os.environ['PATH']}"):
        yield path


def install_fake_aws(exit_code, stderr):
    fake_aws = fake_aws_dir() / "aws"
    fake_aws.write_text(f"#!/bin/sh\necho '{stderr}' >&2\nexit {exit_code}\n")
    fake_aws.chmod(0o755)


@fake_aws_dir
@capfd
def test_get_caller_identity_hides_expired_token_error():
    install_fake_aws(exit_code=254, stderr=(
        "aws: [ERROR]: An error occurred (ExpiredToken) "
        "when calling the GetCallerIdentity operation"
    ))

    assert _get_caller_identity({}) is None
    assert capfd().readouterr().err == ""


@fake_aws_dir
@capfd
def test_get_caller_identity_shows_expired_token_error_when_asked():
    install_fake_aws(exit_code=254, stderr="ExpiredToken")

    assert _get_caller_identity({}, show_errors=True) is None
    assert capfd().readouterr().err == "ExpiredToken\n"


@fake_aws_dir
@capfd
def test_get_caller_identity_shows_unexpected_error():
    install_fake_aws(exit_code=1, stderr="something else went wrong")

    with pytest.raises(subprocess.CalledProcessError):
        _get_caller_identity({})
    assert capfd().readouterr().err == "something else went wrong\n"
