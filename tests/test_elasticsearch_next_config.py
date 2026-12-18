"""Validation of the ``elasticsearch_next`` cluster in public.yml and the inventory"""
import os
from unittest.mock import PropertyMock, patch

import pytest
from unmagic import fixture

from commcare_cloud.environment.exceptions import EnvironmentException
from commcare_cloud.environment.main import Environment
from commcare_cloud.environment.paths import DefaultPaths

TEST_ENVS = os.path.join(os.path.dirname(__file__), 'test_envs')
ES6_HOSTS = ['172.19.3.0', '172.19.3.1']
NEXT = {
    'version': '9.5.7',
    'download_sha256': 'abc',
    'cluster_name': 'es9',
    'memory': '1g',
}


@fixture
def environment():
    env = Environment(DefaultPaths('small_cluster', environments_dir=TEST_ENVS))
    with (
        patch.object(Environment, 'public_vars', new_callable=PropertyMock) as public_vars,
        patch.object(Environment, 'groups', new_callable=PropertyMock) as groups,
    ):
        public_vars.return_value = {}
        groups.return_value = {'elasticsearch': ES6_HOSTS}
        yield env, public_vars, groups


def configure(public=None, next_hosts=None):
    env, public_vars, groups = environment()
    public_vars.return_value = public or {}
    if next_hosts is not None:
        groups.return_value = {'elasticsearch': ES6_HOSTS, 'elasticsearch_next': next_hosts}
    return env


@environment
def test_no_next_cluster():
    env = configure()
    assert env.elasticsearch_next_config is None
    assert env.hq_elasticsearch_groups == [ES6_HOSTS]


@environment
def test_next_cluster_defaults():
    env = configure({'elasticsearch_next': NEXT}, ['172.19.3.2', '172.19.3.3'])
    config = env.elasticsearch_next_config
    assert (config.http_port, config.tcp_port) == (9200, 9300)
    assert config.service_name == 'elasticsearch_next'
    assert config.hq_role == 'secondary'


@environment
def test_next_cluster_on_the_same_hosts():
    env = configure(
        {'elasticsearch_next': {**NEXT, 'http_port': 9201, 'tcp_port': 9301}}, ES6_HOSTS)
    assert env.elasticsearch_next_config.http_port == 9201


@pytest.mark.parametrize("public, next_hosts, error", [
    ({}, ['172.19.3.2'], "public.yml does not set elasticsearch_next"),
    ({'elasticsearch_next': NEXT}, [], "the inventory has no elasticsearch_next hosts"),
    ({'elasticsearch_next': {**NEXT, 'version': '6.8.23'}, 'elasticsearch_version': '6.8.23'},
     ['172.19.3.2'], "version must differ"),
    ({'elasticsearch_next': {**NEXT, 'service_name': 'elasticsearch'}},
     ['172.19.3.2'], "service_name must differ"),
    ({'elasticsearch_next': NEXT}, ['172.19.3.1'], "use 9201 and 9301"),
    ({'elasticsearch_next': {**NEXT, 'http_port': 9201}}, ['172.19.3.1'], "use 9201 and 9301"),
    ({'elasticsearch_next': {**NEXT, 'tcp_port': 9200}}, ['172.19.3.2'], "must differ"),
    ({'elasticsearch_next': {**NEXT, 'hq_role': 'primary'}}, ['172.19.3.2'], "'primary' not in choices"),
    ({'elasticsearch_next': {**NEXT, 'heap': '1g'}}, ['172.19.3.2'], "heap"),
    ({'elasticsearch_next': {k: v for k, v in NEXT.items() if k != 'memory'}},
     ['172.19.3.2'], "memory"),
])
@environment
def test_invalid_next_cluster(public, next_hosts, error):
    env = configure(public, next_hosts)
    with pytest.raises(EnvironmentException, match=error):
        env.elasticsearch_next_config


@pytest.mark.parametrize("es6_hosts, next_hosts, hq_role, replicas", [
    (ES6_HOSTS, None, None, 1),
    (ES6_HOSTS, ['172.19.3.2'], 'secondary', 0),
    (ES6_HOSTS, ['172.19.3.2', '172.19.3.3'], 'secondary', 1),
    (['172.19.3.0'], ['172.19.3.2', '172.19.3.3'], 'secondary', 0),
    (['172.19.3.0'], ['172.19.3.2', '172.19.3.3'], 'default', 1),
    (ES6_HOSTS, ['172.19.3.2'], 'default', 0),
])
@environment
def test_default_replicas_suit_every_cluster_hq_uses(es6_hosts, next_hosts, hq_role, replicas):
    env, public_vars, groups = environment()
    groups.return_value = {'elasticsearch': es6_hosts}
    if next_hosts:
        groups.return_value['elasticsearch_next'] = next_hosts
        public_vars.return_value = {'elasticsearch_next': {**NEXT, 'hq_role': hq_role}}
    # small_cluster has no elasticsearch.yml to set replicas
    assert env.elasticsearch_config.settings.default.number_of_replicas == replicas
