"""deploy-stack and update-config check that the Elasticsearch 9 upgrade is done"""
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from commcare_cloud.commands.ansible import ansible_playbook, elasticsearch_upgrade
from commcare_cloud.commands.ansible.elasticsearch_upgrade import (
    check_upgrade,
    get_upgrade_problems,
)

ES = {'elasticsearch': ['10.0.0.1']}
NEXT = {'version': '9.5.7'}


def environment(public_vars=None, groups=ES):
    return SimpleNamespace(public_vars=public_vars or {}, groups=groups)


@pytest.mark.parametrize("env, problems", [
    (environment({'elasticsearch_version': '9.5.7'}), []),
    (environment({'elasticsearch_version': '6.8.23'}), ["elasticsearch_version is 6.8.23"]),
    (environment(), ["elasticsearch_version is 6.8.23"]),  # the role's default
    (environment({'elasticsearch_version': '9.5.7', 'elasticsearch_next': NEXT}),
     ["elasticsearch_next is still configured"]),
    (environment({'elasticsearch_version': '9.5.7'}, {**ES, 'elasticsearch_next': ['10.0.0.2']}),
     ["elasticsearch_next is still configured"]),
    (environment({'elasticsearch_next': NEXT}, {**ES, 'elasticsearch_next': ['10.0.0.2']}),
     ["elasticsearch_version is 6.8.23", "elasticsearch_next is still configured"]),
    (environment({'elasticsearch_version': '6.8.23'}, {'elasticsearch': []}), []),  # no Elasticsearch
])
def test_upgrade_problems(env, problems):
    found = get_upgrade_problems(env)
    assert len(found) == len(problems)
    for message, start in zip(found, problems):
        assert message.startswith(start)


def test_problems_link_to_the_changelogs():
    upgrade, finish = get_upgrade_problems(
        environment({'elasticsearch_next': NEXT}, {**ES, 'elasticsearch_next': ['10.0.0.2']}))
    assert upgrade.endswith("/changelog/0105-upgrade-to-elasticsearch-9.html")
    assert finish.endswith("/changelog/0106-finish-elasticsearch-9-upgrade.html")


@pytest.mark.parametrize("deadline, today, allowed", [
    (None, date(2030, 1, 1), True),
    (date(2027, 6, 30), date(2027, 6, 30), True),
    (date(2027, 6, 30), date(2027, 7, 1), False),
])
def test_check_refuses_after_the_deadline(deadline, today, allowed):
    with patch.object(elasticsearch_upgrade, 'ES9_UPGRADE_DEADLINE', deadline):
        assert check_upgrade(environment({'elasticsearch_version': '6.8.23'}), today) is allowed


def test_check_allows_a_finished_upgrade_after_the_deadline():
    with patch.object(elasticsearch_upgrade, 'ES9_UPGRADE_DEADLINE', date(2027, 6, 30)):
        assert check_upgrade(environment({'elasticsearch_version': '9.5.7'}), date(2030, 1, 1))


@pytest.mark.parametrize("command", ["DeployStack", "UpdateConfig"])
@pytest.mark.parametrize("allowed, skip, runs", [
    (True, False, True),
    (False, False, False),
    (False, True, True),
])
def test_commands_stop_after_the_deadline(command, allowed, skip, runs):
    module = 'commcare_cloud.commands.ansible.ansible_playbook'
    args = SimpleNamespace(env_name='env', skip_es9_upgrade_check=skip, first_time=False, branch='master')
    with (
        patch(f'{module}.get_environment'),
        patch(f'{module}.check_upgrade', return_value=allowed),
        patch(f'{module}.AnsiblePlaybook.run', return_value=0) as playbook,
        patch(f'{module}.commcare_cloud', return_value=0) as cchq,
        patch(f'{module}.ask', return_value=False),
    ):
        rc = getattr(ansible_playbook, command)(None).run(args, ())
    assert (playbook.called or cchq.called) is runs
    assert rc == (0 if runs else 1)
