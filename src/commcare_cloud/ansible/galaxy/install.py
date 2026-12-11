"""Install the roles and collections in a requirements.yml.

`ansible-galaxy collection install` resolves every collection through the
Galaxy API, several requests per collection made one after another, and spends
most of its time waiting on them. This script handles all collections in
parallel, which takes a fraction of the time. If our download implementation
fails, it warns and falls back to the slow ansible-galaxy instead. Roles are
installed with ansible-galaxy, alongside the collections.

Every role and collection must pin a version. Collection dependencies are
not resolved: each must be listed too, and the install fails if one is
missing.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from ansible.galaxy.dependency_resolution.versioning import meets_requirements

VERSION_URL = (
    "https://galaxy.ansible.com/api/v3/plugin/ansible/content/published"
    "/collections/index/{namespace}/{name}/versions/{version}/"
)
GALAXY = [sys.executable, "-m", "ansible.cli.galaxy"]
DOWNLOAD_TIMEOUT = 60


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("requirements", type=Path, help="A requirements.yml file.")
    parser.add_argument("collections_path", type=Path,
                        help="Install collections in its ansible_collections directory.")
    parser.add_argument("--roles-path", type=Path,
                        help="Install roles here. Required if there are roles.")
    args = parser.parse_args()
    root = args.collections_path / "ansible_collections"

    with open(args.requirements) as f:
        requirements = yaml.safe_load(f) or {}
    unpinned = [
        entry.get("name") or entry.get("src")
        for kind in ("roles", "collections")
        for entry in requirements.get(kind) or []
        if not entry.get("version")
    ]
    if unpinned:
        sys.exit(f"{args.requirements}: add a version to {', '.join(unpinned)}")
    collections = [
        (entry["name"], str(entry["version"]))
        for entry in requirements.get("collections") or []
    ]
    roles = requirements.get("roles") or []
    if roles and args.roles_path is None:
        parser.error(f"{args.requirements} has roles: --roles-path is required")

    # Create each namespace directory, e.g. ansible_collections/community,
    # before installing. Otherwise parallel installs race to create it.
    for name, _ in collections:
        namespace = name.split(".")[0]
        (root / namespace).mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor() as pool:
        jobs = [
            pool.submit(install_collection, name, version, root, Path(tmp))
            for name, version in collections
        ]
        if roles:
            # Without --force, a role installed at another version is kept.
            jobs.append(pool.submit(
                galaxy, "role", "install", "--force",
                "-r", str(args.requirements),
                "-p", str(args.roles_path),
            ))
        errors = [job.exception() for job in jobs if job.exception()]
    if not errors:
        errors = check_dependencies(dict(collections), root)
    if errors:
        sys.exit("\n".join(str(e) for e in errors))


def install_collection(name, version, root, tmp):
    if installed_version(root, name) == version:
        return
    namespace, short_name = name.split(".")
    url = VERSION_URL.format(namespace=namespace, name=short_name, version=version)
    try:
        with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT) as response:
            record = json.load(response)
        url = record["download_url"]  # intentional variable reuse
        tarball = tmp / f"{name}-{version}.tar.gz"
        download(url, tarball, record["artifact"]["sha256"])
    except Exception as e:
        # Fall back to ansible-galaxy on any error: it downloads and checks
        # the collection itself, so the install is still correct, just
        # slower. Galaxy answers 404 for an unknown collection or version,
        # which ansible-galaxy reports clearly. Other errors (connection
        # reset, timeout, checksum mismatch, an unexpected record) get a
        # second try. test_galaxy_requirements.py fails on the warning, so
        # an exception-raising bug in the try block doesn't go unnoticed.
        print(f"WARNING: {url}: {e}. Installing {name} {version} "
              "with ansible-galaxy, which is slower.", file=sys.stderr)
        source = [f"{name}:=={version}"]
    else:
        source = ["--offline", str(tarball)]
    # Replaces another installed version (--force not needed)
    galaxy("collection", "install", "--no-deps", "-p", str(root.parent), *source)
    print(f"Installed {name} {version}")


def download(url, path, sha256):
    """Download url to path, and check that its SHA-256 matches sha256.

    The checksum also catches a truncated download.
    """
    digest = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT) as response, \
            open(path, "wb") as f:
        while chunk := response.read(1024 * 1024):
            digest.update(chunk)
            f.write(chunk)
    if digest.hexdigest() != sha256:
        raise ValueError(
            f"SHA-256 is {digest.hexdigest()}, but Galaxy lists {sha256}")


def galaxy(*args):
    result = subprocess.run([*GALAXY, *args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(
            f"ansible-galaxy {' '.join(args)} failed:\n{result.stdout}{result.stderr}")


def installed_version(root, name):
    manifest = root.joinpath(*name.split("."), "MANIFEST.json")
    if not manifest.exists():
        return None
    with open(manifest) as f:
        return json.load(f)["collection_info"]["version"]


def check_dependencies(collections, root):
    """Return errors for dependencies of collections that are not installed."""
    errors = []
    for name in collections:
        manifest = root.joinpath(*name.split("."), "MANIFEST.json")
        with open(manifest) as f:
            dependencies = json.load(f)["collection_info"]["dependencies"] or {}
        for dependency, spec in dependencies.items():
            version = installed_version(root, dependency)
            if version is None or not meets_requirements(version, spec):
                errors.append(
                    f"{name} requires {dependency} {spec}, but "
                    f"{version or 'no version'} is installed. "
                    f"Add it to the requirements.")
    return errors


if __name__ == "__main__":
    main()
