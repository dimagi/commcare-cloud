import os
from unittest.mock import patch

from unmagic import fixture

from commcare_cloud.commands.ansible.helpers import AnsibleContext
from commcare_cloud.commands.ansible.service import Couchdb2
from commcare_cloud.environment.main import Environment
from commcare_cloud.environment.paths import DefaultPaths


@fixture
def couchdb2_service():
    test_envs = os.path.join(os.path.dirname(__file__), 'test_envs')
    env = Environment(DefaultPaths('small_cluster', environments_dir=test_envs))
    service = Couchdb2(AnsibleContext(None, env))
    with (
        patch.object(service, '_run_ansible_module', return_value=0) as run_module,
        patch(
            'commcare_cloud.commands.ansible.ansible_playbook.run_ansible_playbook',
            return_value=0,
        ) as run_playbook,
    ):
        yield service, run_module, run_playbook


@couchdb2_service
def test_restart_rolls_couchdb_then_restarts_proxies():
    service, run_module, run_playbook = couchdb2_service()

    assert service.execute_action('restart') == 0

    assert run_playbook.call_args.kwargs['playbook'] == 'couchdb2_rolling_restart.yml'
    assert run_playbook.call_args.kwargs['limit'] is None
    assert run_module.call_args_list == [
        (('couchdb2_proxy', 'service', 'name=nginx state=restarted'),),
        (('couchdb2_proxy', 'service', 'name=haproxy state=restarted'),),
    ]


@couchdb2_service
def test_restart_only_couchdb_with_limit():
    service, run_module, run_playbook = couchdb2_service()

    assert service.execute_action('restart', 'demo_server1', 'couchdb2') == 0

    run_module.assert_not_called()
    assert run_playbook.call_args.kwargs['playbook'] == 'couchdb2_rolling_restart.yml'
    assert run_playbook.call_args.kwargs['limit'] == 'demo_server1'


@couchdb2_service
def test_restart_with_limit_on_node_without_proxy():
    service, run_module, run_playbook = couchdb2_service()

    assert service.execute_action('restart', 'demo_server1') == 0

    run_playbook.assert_called_once()
    run_module.assert_not_called()


@couchdb2_service
def test_restart_only_proxy():
    service, run_module, run_playbook = couchdb2_service()

    assert service.execute_action('restart', process_pattern='nginx') == 0

    run_module.assert_called_once_with('couchdb2_proxy', 'service', 'name=nginx state=restarted')
    run_playbook.assert_not_called()


@couchdb2_service
def test_restart_skips_proxies_if_couchdb_fails():
    service, run_module, run_playbook = couchdb2_service()
    run_playbook.return_value = 2

    assert service.execute_action('restart') == 2

    run_module.assert_not_called()


@couchdb2_service
def test_stop_does_not_use_rolling_restart():
    service, run_module, run_playbook = couchdb2_service()

    assert service.execute_action('stop', process_pattern='couchdb2') == 0

    run_module.assert_called_once_with('couchdb2', 'monit', 'name=couchdb2 state=stopped')
    run_playbook.assert_not_called()
