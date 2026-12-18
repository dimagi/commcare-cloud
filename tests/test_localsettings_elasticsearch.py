"""The Elasticsearch settings localsettings.py.j2 renders for HQ

The whole template needs most of an environment's variables, so these tests
render only its Elasticsearch section.
"""
import os

import jinja2
from ansible.plugins.filter.core import FilterModule
from ansible.plugins.test.core import TestModule

from commcare_cloud.environment.paths import ANSIBLE_DIR

TEMPLATE = os.path.join(ANSIBLE_DIR, 'roles', 'commcarehq', 'templates', 'localsettings.py.j2')
ES6_HOSTS = ['10.0.0.2', '10.0.0.1']
NEXT = {'version': '9.5.7', 'http_port': 9201}


def render_section(start, end, **variables):
    with open(TEMPLATE, encoding='utf-8') as f:
        source = f.read()
    begin = source.index(start)
    section = source[begin:source.index(end, begin)]
    env = jinja2.Environment(trim_blocks=True)
    # Ansible's filters and tests, but Jinja's default, which works with Jinja's Undefined
    env.filters = {**FilterModule().filters(), **env.filters}
    env.tests = {**TestModule().tests(), **env.tests}
    defaults = {'ELASTICSEARCH_PORT': 9200, 'localsettings': {}}
    namespace = {}
    exec(env.from_string(section).render({**defaults, **variables}), namespace)
    return {k: v for k, v in namespace.items() if not k.startswith('__')}


def es_settings(**variables):
    return render_section('{% set es_next_hosts', 'ES_SETTINGS =', **variables)


def test_one_cluster():
    assert es_settings(groups={'elasticsearch': ES6_HOSTS}) == {
        'ELASTICSEARCH_HOSTS': ES6_HOSTS,
        'ELASTICSEARCH_PORT': 9200,
        'ELASTICSEARCH_MAJOR_VERSION': 6,
    }


def test_inventory_without_the_next_cluster_ignores_its_settings():
    settings = es_settings(groups={'elasticsearch': ES6_HOSTS}, elasticsearch_next=NEXT)
    assert 'ELASTICSEARCH_SECONDARY_CLUSTER' not in settings


def test_next_cluster_is_secondary():
    settings = es_settings(
        groups={'elasticsearch': ES6_HOSTS, 'elasticsearch_next': ['10.0.1.1', '10.0.1.2']},
        elasticsearch_next=NEXT,
    )
    assert settings == {
        'ELASTICSEARCH_HOSTS': ES6_HOSTS,
        'ELASTICSEARCH_PORT': 9200,
        'ELASTICSEARCH_SECONDARY_CLUSTER': {
            'HOSTS': ['10.0.1.1', '10.0.1.2'],
            'PORT': 9201,
            'MAJOR_VERSION': 9,
        },
        'ES_REINDEX_REMOTE_HOST': 'http://10.0.0.1:9200',
        'ELASTICSEARCH_MAJOR_VERSION': 6,
    }


def test_next_cluster_through_its_coordinators():
    settings = es_settings(
        groups={
            'elasticsearch': ES6_HOSTS,
            'es_coordinator': ['10.0.0.9'],
            'elasticsearch_next': ['10.0.1.1', '10.0.1.2'],
            'es_next_coordinator': ['10.0.1.9'],
        },
        elasticsearch_next={**NEXT, 'http_port': 9200},
    )
    assert settings['ELASTICSEARCH_HOSTS'] == ['10.0.0.9']
    assert settings['ELASTICSEARCH_SECONDARY_CLUSTER']['HOSTS'] == ['10.0.1.9']
    assert settings['ELASTICSEARCH_SECONDARY_CLUSTER']['PORT'] == 9200


def test_next_cluster_is_default():
    settings = es_settings(
        groups={'elasticsearch': ES6_HOSTS, 'elasticsearch_next': ['10.0.1.1']},
        elasticsearch_next={**NEXT, 'hq_role': 'default'},
        localsettings={'ELASTICSEARCH_MAJOR_VERSION': 6},
    )
    assert settings == {
        'ELASTICSEARCH_HOSTS': ['10.0.1.1'],
        'ELASTICSEARCH_PORT': 9201,
        'ELASTICSEARCH_MAJOR_VERSION': 9,
    }


def test_sub_index_flags():
    settings = render_section(
        "{% for sub_index in", "\n\n", localsettings={
            'ES_CASE_SEARCH_BHA_INDEX_MULTIPLEXED': True,
            'ES_CASE_SEARCH_BHA_INDEX_SWAPPED': False,
            'ES_CASE_SEARCH_CC_PERF_INDEX_SWAPPED': True,
        })
    assert settings == {
        'ES_CASE_SEARCH_BHA_INDEX_MULTIPLEXED': True,
        'ES_CASE_SEARCH_BHA_INDEX_SWAPPED': False,
        'ES_CASE_SEARCH_CC_PERF_INDEX_SWAPPED': True,
    }
