"""Ops commands act on the Elasticsearch cluster public.yml describes"""
import os
from unittest.mock import PropertyMock, patch

import pytest
from unmagic import fixture

from commcare_cloud.commands.ansible.helpers import AnsibleContext
from commcare_cloud.commands.ansible.service import (
    Elasticsearch,
    ElasticsearchClassic,
    ElasticsearchNext,
    ElasticsearchNextClassic,
)
from commcare_cloud.commands.inventory_lookup.inventory_lookup import ForwardPort
from commcare_cloud.environment.main import Environment
from commcare_cloud.environment.paths import DefaultPaths

TEST_ENVS = os.path.join(os.path.dirname(__file__), 'test_envs')


@fixture
def public_vars():
    env = Environment(DefaultPaths('small_cluster', environments_dir=TEST_ENVS))
    with patch.object(Environment, 'public_vars', new_callable=PropertyMock) as public_vars:
        public_vars.return_value = {}
        yield env, public_vars


@public_vars
def test_service_defaults():
    env, _ = public_vars()
    service = ElasticsearchClassic(AnsibleContext(None, env))
    assert service.service_name == 'elasticsearch'
    assert service.inventory_groups == ['elasticsearch']
    assert service.log_location == '/opt/data/(ecrypt)/elasticsearch-<version>/logs'


@public_vars
def test_service_uses_public_vars():
    env, public = public_vars()
    public.return_value = {'elasticsearch_version': '6.8.23', 'elasticsearch_service_name': 'es'}
    service = ElasticsearchClassic(AnsibleContext(None, env))
    assert service.service_name == 'es'
    assert service.log_location == '/opt/data/(ecrypt)/elasticsearch-6.8.23/logs'
    with patch.object(service, '_run_ansible_module', return_value=0) as run_module:
        assert service.execute_action('stop') == 0
    run_module.assert_called_once_with('elasticsearch', 'service', 'name=es state=stopped')


@public_vars
def test_status_checks_the_cluster_service():
    env, public = public_vars()
    public.return_value = {'elasticsearch_service_name': 'es'}
    service = Elasticsearch(AnsibleContext(None, env))
    with patch.object(ElasticsearchClassic, '_run_ansible_module', return_value=0) as run_module:
        assert service.execute_action('status') == 0
    run_module.assert_called_once_with('elasticsearch', 'shell', 'service es status')


@public_vars
def test_forward_port_uses_the_http_port():
    env, public = public_vars()
    assert ForwardPort.get_service(env, 'elasticsearch') == ('elasticsearch[0]', 9200, '/')
    public.return_value = {'elasticsearch_http_port': 9201}
    assert ForwardPort.get_service(env, 'elasticsearch') == ('elasticsearch[0]', 9201, '/')


@public_vars
def test_next_cluster_service():
    env, public = public_vars()
    public.return_value = {
        'elasticsearch_version': '6.8.23',
        'elasticsearch_next': {'version': '9.5.7', 'service_name': 'es9', 'http_port': 9201},
    }
    service = ElasticsearchNextClassic(AnsibleContext(None, env))
    assert service.inventory_groups == ['elasticsearch_next']
    assert service.service_name == 'es9'
    assert service.log_location == '/opt/data/(ecrypt)/elasticsearch-9.5.7/logs'
    with patch.object(service, '_run_ansible_module', return_value=0) as run_module:
        assert service.execute_action('restart') == 0
    run_module.assert_called_once_with('elasticsearch_next', 'service', 'name=es9 state=restarted')
    assert ForwardPort.get_service(env, 'elasticsearch-next') == ('elasticsearch_next[0]', 9201, '/')


@public_vars
def test_next_cluster_service_defaults():
    env, _ = public_vars()
    assert ElasticsearchNextClassic(AnsibleContext(None, env)).service_name == 'elasticsearch_next'
    assert ForwardPort.get_service(env, 'elasticsearch-next') == ('elasticsearch_next[0]', 9200, '/')


@pytest.mark.parametrize("service_class, pillow_actions, extra_args", [
    (Elasticsearch, ['stop', 'start'], []),
    (ElasticsearchNext, [], ['-e', 'elasticsearch_cluster_group=elasticsearch_next']),
])
@public_vars
def test_restart(service_class, pillow_actions, extra_args):
    env, _ = public_vars()
    service = service_class(AnsibleContext(None, env))
    module = 'commcare_cloud.commands.ansible'
    with (
        patch(f'{module}.service.ask', return_value=True),
        patch(f'{module}.service.Pillowtop.run', return_value=0) as pillows,
        patch(f'{module}.ansible_playbook.run_ansible_playbook') as playbook,
    ):
        service.execute_action('restart')
    assert [c.kwargs['action'] for c in pillows.call_args_list] == pillow_actions
    assert playbook.call_args.kwargs['playbook'] == 'es_rolling_restart.yml'
    assert playbook.call_args.kwargs['unknown_args'] == ['--tags=action_stop,action_start'] + extra_args
