import hashlib
import importlib.util
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
import yaml

from commcare_cloud.environment.paths import ANSIBLE_DIR

REQUIREMENTS_YML = os.path.join(ANSIBLE_DIR, 'galaxy', 'requirements.yml')
INSTALL_PY = os.path.join(ANSIBLE_DIR, 'galaxy', 'install.py')


def requirements():
    with open(REQUIREMENTS_YML) as f:
        data = yaml.safe_load(f)
    return [
        entry
        for kind in ('roles', 'collections')
        for entry in data.get(kind) or []
    ]


def test_no_collections_on_sys_path():
    # Ansible also loads collections from sys.path, after the pinned ones.
    # A package that installs some, like the ansible package, would let a
    # playbook use a collection requirements.yml doesn't pin.
    assert [p for p in sys.path if (Path(p) / 'ansible_collections').is_dir()] == []


def test_install_requires_versions():
    result = run_install({
        'roles': [{'name': 'ANXS.cron'}, {'src': 'https://example.com/role.tar.gz'}],
        'collections': [{'name': 'ansible.posix'}, {'name': 'ansible.utils', 'version': '4.1.0'}],
    })
    assert result.returncode == 1
    assert result.stderr == (
        "requirements.yml: add a version to "
        "ANXS.cron, https://example.com/role.tar.gz, ansible.posix\n")
    assert result.stdout == ''


def test_install_downloads_collection_tarball():
    # install.py gets each collection's record, which gives the tarball's
    # URL and SHA-256, from a URL it builds itself. If Galaxy stops serving
    # records there, install.py warns and falls back to ansible-galaxy,
    # which is much slower.
    [collection] = [e for e in requirements() if e.get('name') == 'ansible.posix']
    for delay in [2, 5, None]:
        result = run_install({'collections': [collection]})
        # Retry intermittent network errors. A 404 means the URL is wrong.
        if result.returncode == 0 and not result.stderr or 'HTTP Error 404' in result.stderr:
            break
        if delay:
            time.sleep(delay)
    if result.returncode and 'HTTP Error' not in result.stderr:
        # Galaxy never answered. Any answer, even an error, is tested.
        pytest.skip(f"Galaxy is unreachable:\n{result.stderr}")
    assert result.stderr == ''
    assert result.returncode == 0
    assert result.stdout == f"Installed ansible.posix {collection['version']}\n"


def test_download_checks_sha256():
    install = load_install_py()
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / 'source.tar.gz'
        source.write_bytes(b'collection')
        target = Path(tmp) / 'target.tar.gz'
        install.download(source.as_uri(), target, hashlib.sha256(b'collection').hexdigest())
        assert target.read_bytes() == b'collection'


def test_download_rejects_wrong_sha256():
    install = load_install_py()
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / 'source.tar.gz'
        source.write_bytes(b'tampered')
        with pytest.raises(ValueError, match='SHA-256 is'):
            install.download(
                source.as_uri(), Path(tmp) / 'target.tar.gz',
                hashlib.sha256(b'collection').hexdigest())


def load_install_py():
    spec = importlib.util.spec_from_file_location('galaxy_install', INSTALL_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_install(requirements):
    """Run install.py on these requirements, isolated from any Ansible setup."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / 'requirements.yml').write_text(yaml.safe_dump(requirements))
        (tmp / 'ansible.cfg').touch()
        env = {
            **os.environ,
            'ANSIBLE_CONFIG': str(tmp / 'ansible.cfg'),
            'ANSIBLE_HOME': str(tmp / 'home'),
            'ANSIBLE_COLLECTIONS_PATH': str(tmp / 'collections'),
        }
        return subprocess.run(
            [sys.executable, INSTALL_PY, 'requirements.yml', 'collections',
             '--roles-path', 'roles'],
            cwd=tmp,
            env=env,
            capture_output=True,
            text=True,
        )
