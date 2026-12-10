import os

import pytest
import yaml

from commcare_cloud.environment.paths import ANSIBLE_DIR

REQUIREMENTS_YML = os.path.join(ANSIBLE_DIR, 'galaxy', 'requirements.yml')


def requirements():
    with open(REQUIREMENTS_YML) as f:
        data = yaml.safe_load(f)
    return [
        entry
        for kind in ('roles', 'collections')
        for entry in data.get(kind) or []
    ]


@pytest.mark.parametrize(
    'entry', requirements(), ids=lambda e: e.get('name') or e['src'])
def test_version_is_pinned(entry):
    # An unpinned entry installs whatever is newest when uv builds the
    # commcare-cloud-galaxy package.
    assert entry.get('version')
