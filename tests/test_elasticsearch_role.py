"""Tests of the files the elasticsearch role writes

The expected output of each scenario is under
``tests/elasticsearch_role/<scenario>/expected/``. The ``es6-*`` expected files
were generated from master before the role was changed to run a second cluster:
a change to them changes the files of existing Elasticsearch 6 environments,
and on a single-node cluster a changed config restarts Elasticsearch. After an
intended change, regenerate them with::

    python -m tests.elasticsearch_role_render --update
"""
import difflib

import pytest

from tests.elasticsearch_role_render import read_expected, render_scenario, scenario_names

_rendered = {}


def rendered(name):
    if name not in _rendered:
        _rendered[name] = render_scenario(name)
    return _rendered[name]


@pytest.mark.parametrize("name", scenario_names())
def test_rendered_files_match_expected(name):
    actual = rendered(name)
    expected = read_expected(name)
    assert _paths(actual) == _paths(expected)
    diffs = [
        "".join(difflib.unified_diff(
            expected[play][host][path].splitlines(keepends=True),
            content.splitlines(keepends=True),
            f"expected {play} {host} {path}",
            f"actual {play} {host} {path}",
        ))
        for play, hosts in actual.items()
        for host, files in hosts.items()
        for path, content in files.items()
        if content != expected[play][host][path]
    ]
    assert not diffs, "\n".join(diffs)


def _paths(rendered):
    return sorted(
        (play, host, path)
        for play, hosts in rendered.items()
        for host, files in hosts.items()
        for path in files
    )
