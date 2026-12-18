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
import yaml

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


ES9_CONF = "/etc/elasticsearch-9.5.7/elasticsearch.yml"
STAGING_MASTERS = ["10.0.1.1", "10.0.1.2", "10.0.1.3"]
PRODUCTION_MASTERS = ["10.0.2.1", "10.0.2.2", "10.0.2.3"]


def es_config(name, host, play="elasticsearch", path=ES9_CONF):
    return yaml.safe_load(rendered(name)[play][host][path])


@pytest.mark.parametrize("name, host", [
    ("es9-monolith", "10.0.0.5"),
    ("es9-staging", "10.0.1.1"),
    ("es9-production", "10.0.2.11"),
])
def test_es9_settings_for_every_node(name, host):
    config = es_config(name, host)
    assert config["transport.port"] == 9300
    assert config["http.port"] == 9200
    assert config["xpack.security.enabled"] is False
    assert config["action.auto_create_index"] is False
    for removed in ["transport.tcp.port", "node.max_local_storage_nodes", "node.master", "node.data",
                    "discovery.zen.minimum_master_nodes", "discovery.zen.ping.unicast.hosts", "cloud"]:
        assert removed not in config


def test_es9_single_node():
    config = es_config("es9-monolith", "10.0.0.5")
    assert config["discovery.type"] == "single-node"
    assert "node.roles" not in config
    assert "cluster.initial_master_nodes" not in config


@pytest.mark.parametrize("host, roles", [
    ("10.0.1.1", ["master", "data"]),
    ("10.0.1.2", ["master", "data"]),
    ("10.0.1.3", ["master", "data"]),
    ("10.0.1.4", ["data"]),
    ("10.0.1.5", ["data"]),
    ("10.0.1.6", []),  # coordinator
])
def test_es9_staging_node_roles(host, roles):
    config = es_config("es9-staging", host)
    assert config["node.roles"] == roles
    assert config["cluster.initial_master_nodes"] == STAGING_MASTERS
    assert config["discovery.seed_hosts"] == [f"10.0.1.{n}:9300" for n in range(1, 7)]
    assert "discovery.type" not in config
    assert config["reindex.remote.whitelist"] == "10.0.9.1:9200,10.0.9.2:9200"


@pytest.mark.parametrize("host, roles", [
    ("10.0.2.1", ["master"]),
    ("10.0.2.2", ["master"]),
    ("10.0.2.3", ["master"]),
    ("10.0.2.11", ["data"]),
    ("10.0.2.12", ["data"]),
    ("10.0.2.21", []),  # coordinator
    ("10.0.2.22", []),
])
def test_es9_production_node_roles(host, roles):
    config = es_config("es9-production", host)
    assert config["node.roles"] == roles
    assert config["cluster.initial_master_nodes"] == PRODUCTION_MASTERS
    assert "reindex.remote.whitelist" not in config


def test_es9_uses_the_distribution_jvm_and_logging_config():
    files = rendered("es9-monolith")["elasticsearch"]["10.0.0.5"]
    conf = "/etc/elasticsearch-9.5.7"
    assert files[f"{conf}/jvm.options"] == "(copy of /opt/elasticsearch-9.5.7/config/jvm.options on the host)\n"
    assert files[f"{conf}/log4j2.properties"] == (
        "(copy of /opt/elasticsearch-9.5.7/config/log4j2.properties on the host)\n")
    heap = files[f"{conf}/jvm.options.d/heap.options"].splitlines()
    assert heap[1:] == [
        "-Xms2048m",
        "-Xmx2048m",
        "-XX:HeapDumpPath=/opt/data/elasticsearch-9.5.7/logs/heapdump.hprof",
        "-XX:ErrorFile=/opt/data/elasticsearch-9.5.7/logs/hs_err_pid%p.log",
    ]


def test_es9_heap_options_disable_base64_intrinsics_where_configured():
    coordinator = rendered("es9-production")["elasticsearch"]["10.0.2.21"]
    data = rendered("es9-production")["elasticsearch"]["10.0.2.11"]
    heap = "/etc/elasticsearch-9.5.7/jvm.options.d/heap.options"
    assert "-XX:-UseBASE64Intrinsics" in coordinator[heap].splitlines()
    assert "-XX:-UseBASE64Intrinsics" not in data[heap]


def test_es9_runs_on_its_bundled_jdk():
    unit = rendered("es9-monolith")["elasticsearch"]["10.0.0.5"]["/etc/systemd/system/elasticsearch.service"]
    assert "Environment=ES_PATH_CONF=/etc/elasticsearch-9.5.7\n" in unit
    assert "ExecStart=/opt/elasticsearch-9.5.7/bin/elasticsearch" in unit
    assert "JAVA_HOME" not in unit


@pytest.mark.parametrize("next_name, es6_name", [
    ("next-monolith", "es6-monolith"),
    ("next-separate", "es6-production"),
])
def test_next_cluster_leaves_the_current_cluster_unchanged(next_name, es6_name):
    assert rendered(next_name)["elasticsearch"] == read_expected(es6_name)["elasticsearch"]


def test_next_cluster_beside_the_current_one():
    files = rendered("next-monolith")["elasticsearch_next"]["10.0.0.5"]
    config = yaml.safe_load(files[ES9_CONF])
    assert config["cluster.name"] == "mono-es9"
    assert config["http.port"] == 9201
    assert config["transport.port"] == 9301
    assert config["discovery.type"] == "single-node"
    assert config["path.data"] == "/opt/data/elasticsearch-9.5.7/data"
    assert config["reindex.remote.whitelist"] == "10.0.0.5:9200"
    assert config["action.auto_create_index"] is False
    assert "path.repo" not in config
    assert "-Xmx1024m" in files["/etc/elasticsearch-9.5.7/jvm.options.d/heap.options"].splitlines()
    assert "/etc/systemd/system/elasticsearch_next.service" in files
    monit = files["/etc/monit/conf.d/elasticsearch_next"]
    assert "group elasticsearch_next\n" in monit
    assert "/bin/systemctl stop elasticsearch_next" in monit
    # no snapshots: the next cluster is temporary
    assert not [path for path in files if "snapshot" in path or path.startswith("/etc/cron.d/")]


@pytest.mark.parametrize("host, roles", [
    ("10.0.3.1", ["master"]),
    ("10.0.3.11", ["data"]),
    ("10.0.3.21", []),
])
def test_next_cluster_on_its_own_hosts(host, roles):
    files = rendered("next-separate")["elasticsearch_next"][host]
    config = yaml.safe_load(files[ES9_CONF])
    assert config["cluster.name"] == "prodtestes9"
    assert config["http.port"] == 9200
    assert config["node.roles"] == roles
    assert config["cluster.initial_master_nodes"] == ["10.0.3.1", "10.0.3.2", "10.0.3.3"]
    assert sorted(config["discovery.seed_hosts"]) == sorted(
        f"10.0.3.{n}:9300" for n in [1, 2, 3, 11, 12, 21])
    assert sorted(config["reindex.remote.whitelist"].split(",")) == sorted(
        f"10.0.2.{n}:9200" for n in [1, 2, 3, 11, 12, 21, 22])
    assert "path.repo" not in config
    assert "/usr/local/sbin/create_es_snapshot_elasticsearch_next.py" not in files
    assert sorted(p for p in files if p.startswith("/etc/cron.d/")) == [
        "/etc/cron.d/delete_older_es_logs_elasticsearch_next"]


def test_rolling_restart_acts_on_the_cluster_service():
    tasks = render_tasks("es6-monolith", "es_rolling_restart.yml")
    commands = _task_commands(tasks["10.0.0.5"])
    assert commands["stop node"] == "service elasticsearch stopped"
    assert commands["start node"] == "service elasticsearch started"
    assert commands["kill elasticsearch instances"] == "pkill -f '[e]s.path.home=/opt/elasticsearch-6.8.23'"
    assert "-XPUT 10.0.0.5:9200/_cluster/settings" in commands["disable cluster routing"]
    assert "http://10.0.0.5:9200 " in commands["wait for node to restart"]
    assert "10.0.0.5:9200/_cat/health" in commands["wait for cluster to stabilize"]
    assert commands["disable cluster routing"].endswith(
        """-d '{"transient" : {"cluster.routing.allocation.enable" : "none" }}'""")
    assert commands["enable cluster routing"].endswith(
        """-d '{"transient" : {"cluster.routing.allocation.enable" : "all" }}'""")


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


def test_es9_rolling_restart_allocates_primaries_with_persistent_settings():
    commands = _task_commands(render_tasks("es9-staging", "es_rolling_restart.yml")["10.0.1.4"])
    assert commands["disable cluster routing"].endswith(
        """-d '{"persistent" : {"cluster.routing.allocation.enable" : "primaries" }}'""")
    assert commands["enable cluster routing"].endswith(
        """-d '{"persistent" : {"cluster.routing.allocation.enable" : null }}'""")
    assert commands["kill elasticsearch instances"] == "pkill -f '[e]s.path.home=/opt/elasticsearch-9.5.7'"


def test_rolling_restart_of_the_next_cluster():
    extra_vars = {"elasticsearch_cluster_group": "elasticsearch_next"}
    tasks = render_tasks("next-separate", "es_rolling_restart.yml", extra_vars)
    assert sorted(tasks) == sorted(f"10.0.3.{n}" for n in [1, 2, 3, 11, 12, 21])
    commands = _task_commands(tasks["10.0.3.11"])
    assert commands["kill elasticsearch instances"] == "pkill -f '[e]s.path.home=/opt/elasticsearch-9.5.7'"
    assert commands["disable cluster routing"].endswith(
        """-d '{"persistent" : {"cluster.routing.allocation.enable" : "primaries" }}'""")
    assert "10.0.3.11:9200/_cat/health" in commands["wait for cluster to stabilize"]
    services = [task["args"] for task in tasks["10.0.3.11"] if task["action"].endswith("service")]
    assert {args["name"] for args in services} == {"elasticsearch_next"}


def test_rolling_restart_of_the_next_cluster_beside_the_current_one():
    extra_vars = {"elasticsearch_cluster_group": "elasticsearch_next"}
    commands = _task_commands(render_tasks("next-monolith", "es_rolling_restart.yml", extra_vars)["10.0.0.5"])
    assert "10.0.0.5:9201/_cat/health" in commands["wait for cluster to stabilize"]
    assert commands["kill elasticsearch instances"] == "pkill -f '[e]s.path.home=/opt/elasticsearch-9.5.7'"


def test_ping_checks_both_clusters():
    tasks = render_tasks("next-monolith", "ping.yml")
    args = {task["name"]: task["args"] for task in tasks["10.0.0.5"]}
    assert args["Check elasticsearch status"]["_raw_params"] == "systemctl status elasticsearch"
    assert args["Get ES status"]["url"] == "http://10.0.0.5:9200/_cluster/health"
    assert args["Check elasticsearch_next status"]["_raw_params"] == "systemctl status elasticsearch_next"
    assert args["Get elasticsearch_next status"]["url"] == "http://10.0.0.5:9201/_cluster/health"


def test_remove_the_next_cluster_service_once_it_is_the_standard_one():
    rendered_tasks = render_tasks("es9-monolith", "remove_elasticsearch_next.yml")["10.0.0.5"]
    tasks = {task["name"]: task for task in rendered_tasks}
    assert tasks["Stop and disable the elasticsearch_next service"]["args"]["name"] == "elasticsearch_next"
    removed = tasks["Remove the elasticsearch_next files"]["loop"]
    assert removed == [
        "/etc/systemd/system/elasticsearch_next.service",
        "/etc/monit/conf.d/elasticsearch_next",
        "/etc/cron.d/delete_older_es_logs_elasticsearch_next",
        "/etc/cron.d/create_es_snapshot_elasticsearch_next",
        "/usr/local/sbin/delete_older_es_logs_elasticsearch_next.sh",
        "/usr/local/sbin/create_es_snapshot_elasticsearch_next.py",
        "/usr/local/sbin/check_snapshot_status_elasticsearch_next.py",
    ]
    # every file the next cluster had, beside or apart from the current one
    next_files = {
        path
        for name in ["next-monolith", "next-separate"]
        for files in rendered(name)["elasticsearch_next"].values()
        for path in files
        if not path.startswith("/etc/elasticsearch-")
    }
    assert next_files <= set(removed)
