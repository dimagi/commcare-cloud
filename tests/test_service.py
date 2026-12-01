import os
from unittest.mock import patch

import pytest
from unmagic import fixture

from commcare_cloud.commands.ansible.helpers import AnsibleContext, ProcessDescriptor
from commcare_cloud.commands.ansible.service import Kafka, get_managed_service_options, get_processes_by_host, \
    optimize_process_operations
from commcare_cloud.environment.main import Environment
from commcare_cloud.environment.paths import DefaultPaths

process_descriptors = [
    ProcessDescriptor("h1", "p1", 0, "p1-0"),
    ProcessDescriptor("h1", "p1", 1, "p1-1"),
    ProcessDescriptor("h2", "p1", 2, "p1-2"),
    ProcessDescriptor("h1", "p2", 0, "p2-0"),
    ProcessDescriptor("h3", "p3", 0, "p3-0"),
    ProcessDescriptor("h4", "p3", 0, "p3-0"),
]


def test_get_managed_service_options():
    options = get_managed_service_options(process_descriptors)
    assert options == [
        'p1:[0-2]',
        'p2',
        'p3',
    ], options


@pytest.mark.parametrize("all_hosts,process_descriptors,process_pattern,expected_response", [
    # no filtering
    (['h1', 'h2', 'h3', 'h4'], process_descriptors, None, {
        'h1': ['p1-0', 'p1-1', 'p2-0'],
        'h2': ['p1-2'],
        'h3': ['p3-0'],
        'h4': ['p3-0']
    }),
    # filter hosts
    (['h1', 'h3'], process_descriptors, None, {
        'h1': ['p1-0', 'p1-1', 'p2-0'],
        'h3': ['p3-0']
    }),
    # filter processes
    (['h1', 'h2', 'h3', 'h4'], process_descriptors, 'p3', {
        'h3': ['p3-0'],
        'h4': ['p3-0'],
    }),
    # filter process and host
    (['h3'], process_descriptors, 'p3', {
        'h3': ['p3-0'],
    }),
    # filter process with num
    (['h1', 'h2'], process_descriptors, 'p1:1', {
        'h1': ['p1-1'],
    }),
    # filter just process for process with multiple instances
    (['h1', 'h2'], process_descriptors, 'p1', {
        'h1': ['p1-0', 'p1-1'],
        'h2': ['p1-2'],
    }),
    # filter multiple services
    (['h1', 'h2'], process_descriptors, 'p1:1,p2:0', {
        'h1': ['p1-1', 'p2-0'],
    })
])
def test_get_processes_by_host(all_hosts, process_descriptors, process_pattern, expected_response):
    processes_by_host = get_processes_by_host(all_hosts, process_descriptors, process_pattern)

    # sort for comparison
    processes_by_host = {
        hosts: sorted(process)
        for hosts, process in processes_by_host.items()
    }
    assert processes_by_host == expected_response


def test_optimized_process_operations():
    all_processes_by_host = {
        'h1': ['p1', 'p2'],
        'h2': ['p3', 'p4'],
        'h3': ['p5'],
    }
    process_host_mapping = {
        'h1': ['p1', 'p2'],
        'h2': ['p3', ],
        'h3': ['p5', ],
    }
    opt_process_host_mapping = optimize_process_operations(all_processes_by_host, process_host_mapping)
    assert opt_process_host_mapping == {('h2',): ['p3'], ('h1', 'h3'): ['all']}


@fixture
def kafka_service():
    test_envs = os.path.join(os.path.dirname(__file__), 'test_envs')
    env = Environment(DefaultPaths('small_cluster', environments_dir=test_envs))
    service = Kafka(AnsibleContext(None, env))
    with (
        patch.object(service, '_run_ansible_module', return_value=0) as run_module,
        patch(
            'commcare_cloud.commands.ansible.ansible_playbook.run_ansible_playbook',
            return_value=0,
        ) as run_playbook,
    ):
        yield service, run_module, run_playbook


@kafka_service
def test_kafka_restart_restarts_zookeeper_then_rolls_kafka():
    service, run_module, run_playbook = kafka_service()

    assert service.execute_action('restart') == 0

    run_module.assert_called_once_with('zookeeper', 'service', 'name=zookeeper-server state=restarted')
    assert run_playbook.call_args.kwargs['playbook'] == 'kafka_rolling_restart.yml'
    assert run_playbook.call_args.kwargs['limit'] is None


@kafka_service
def test_kafka_restart_only_kafka():
    service, run_module, run_playbook = kafka_service()

    assert service.execute_action('restart', 'demo_server0', 'kafka') == 0

    run_module.assert_not_called()
    assert run_playbook.call_args.kwargs['playbook'] == 'kafka_rolling_restart.yml'
    assert run_playbook.call_args.kwargs['limit'] == 'demo_server0'


@kafka_service
def test_kafka_restart_only_zookeeper():
    service, run_module, run_playbook = kafka_service()

    assert service.execute_action('restart', process_pattern='zookeeper') == 0

    run_module.assert_called_once_with('zookeeper', 'service', 'name=zookeeper-server state=restarted')
    run_playbook.assert_not_called()


@kafka_service
def test_kafka_restart_skips_kafka_if_zookeeper_fails():
    service, run_module, run_playbook = kafka_service()
    run_module.return_value = 2

    assert service.execute_action('restart') == 2

    run_playbook.assert_not_called()


@kafka_service
def test_kafka_stop_does_not_use_rolling_restart():
    service, run_module, run_playbook = kafka_service()

    assert service.execute_action('stop', process_pattern='kafka') == 0

    run_module.assert_called_once_with('kafka', 'service', 'name=kafka-server state=stopped')
    run_playbook.assert_not_called()
