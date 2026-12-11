"""Install the roles and collections in requirements.yml into the wheel.

`uv sync` builds this package when requirements.yml changes (see cache-keys
in pyproject.toml), so the roles and collections are installed with the rest
of commcare-cloud's dependencies.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

PACKAGE = "commcare_cloud_galaxy"


class GalaxyBuildHook(BuildHookInterface):

    def initialize(self, version, build_data):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        collections = tmp / "collections"
        roles = tmp / "roles"
        config = tmp / "ansible.cfg"
        config.touch()
        env = {
            **os.environ,
            # Don't use the user's or the system's Ansible config or files.
            "ANSIBLE_CONFIG": str(config),
            "ANSIBLE_HOME": str(tmp / "home"),
            "ANSIBLE_COLLECTIONS_PATH": str(collections),
        }
        root = Path(self.root)
        subprocess.run(
            [
                sys.executable, str(root / "install.py"),
                str(root / "requirements.yml"),
                str(collections),
                "--roles-path", str(roles),
            ],
            env=env,
            check=True,
        )
        # Nothing is created when there is nothing to install.
        (collections / "ansible_collections").mkdir(parents=True, exist_ok=True)
        roles.mkdir(exist_ok=True)
        build_data["force_include"][str(collections / "ansible_collections")] = \
            f"{PACKAGE}/ansible_collections"
        build_data["force_include"][str(roles)] = f"{PACKAGE}/roles"

    def finalize(self, version, build_data, artifact_path):
        self._tmp.cleanup()
