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

from tests.elasticsearch_role_render import (
    read_expected,
    render_scenario,
    render_tasks,
    scenario_names,
)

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


def test_rolling_restart_acts_on_the_cluster_service():
    tasks = render_tasks("es6-monolith", "es_rolling_restart.yml")
    commands = _task_commands(tasks["10.0.0.5"])
    assert commands["stop node"] == "service elasticsearch stopped"
    assert commands["start node"] == "service elasticsearch started"
    assert commands["kill elasticsearch instances"] == "pkill -f '[e]s.path.home=/opt/elasticsearch-6.8.23'"
    assert "-XPUT 10.0.0.5:9200/_cluster/settings" in commands["disable cluster routing"]
    assert "http://10.0.0.5:9200 " in commands["wait for node to restart"]
    assert "10.0.0.5:9200/_cat/health" in commands["wait for cluster to stabilize"]


def _task_commands(tasks):
    """Summarise each task as one string: its command, or "<module> <name> <state>\""""
    return {
        task["name"]: task["args"].get("_raw_params")
        or f"{task['action'].split('.')[-1]} {task['args'].get('name')} {task['args'].get('state')}"
        for task in tasks
    }


def test_ping_checks_the_cluster_service_and_port():
    tasks = render_tasks("es6-monolith", "ping.yml", {
        "elasticsearch_http_port": 9201,
        "elasticsearch_service_name": "es",
    })
    args = {task["name"]: task["args"] for task in tasks["10.0.0.5"]}
    assert args["Check elasticsearch status"]["_raw_params"] == "systemctl status es"
    assert args["Get ES status"]["url"] == "http://10.0.0.5:9201/_cluster/health"
