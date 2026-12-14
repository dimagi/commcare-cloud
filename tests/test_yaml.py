import os
from pathlib import Path
from tempfile import TemporaryDirectory

from unmagic import fixture

from commcare_cloud.yaml import read_yaml_file


@fixture
def tmp_cwd():
    """Run the test in an empty temporary working directory"""
    old = os.getcwd()
    with TemporaryDirectory() as tmp:
        os.chdir(tmp)
        try:
            yield Path(tmp)
        finally:
            os.chdir(old)


@tmp_cwd
def test_read_yaml_file_with_relative_path():
    Path("vars.yml").write_text("key: value\n")
    assert read_yaml_file("vars.yml") == {"key": "value"}
