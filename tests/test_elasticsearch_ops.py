"""Ops commands act on the Elasticsearch cluster public.yml describes"""
import os
from unittest.mock import PropertyMock, patch

from unmagic import fixture

from commcare_cloud.commands.ansible.helpers import AnsibleContext
from commcare_cloud.commands.ansible.service import Elasticsearch, ElasticsearchClassic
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
