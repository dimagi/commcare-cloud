import re
import sys
from abc import ABCMeta, abstractmethod, abstractproperty
from collections import OrderedDict, defaultdict
from itertools import groupby

import attr

from commcare_cloud.cli_utils import ask
from commcare_cloud.colors import color_error
from commcare_cloud.commands.ansible.helpers import (
    AnsibleContext,
    get_all_supervisor_processes_by_host,
    get_celery_workers,
    get_django_webworker_name,
    get_formplayer_spring_instance_name,
    get_pillowtop_processes,
)
from commcare_cloud.commands.ansible.run_module import run_ansible_module
from commcare_cloud.commands.command_base import Argument, CommandBase
from commcare_cloud.textui import indent, puts

ACTIONS = ['start', 'stop', 'restart', 'status', 'logs', 'help']

STATES = {
    'start': 'started',
    'stop': 'stopped',
    'restart': 'restarted',
    'status': 'status'
}

MONIT_MANAGED_SERVICES = ['postgresql', 'pgbouncer', 'redis', 'couchdb2']

COMMCARE_INVENTORY_GROUPS = ['webworkers', 'celery', 'pillowtop', 'formplayer', 'proxy']


@attr.s
class ServiceOption(object):
    name = attr.ib()
    sub_options = attr.ib(default=None)


class ServiceBase(metaclass=ABCMeta):
    """Base class for all services."""

    @abstractproperty
    def name(self):
        """Name of the service shown on the command line."""
        raise NotImplementedError

    @abstractproperty
    def inventory_groups(self):
        """Inventory groups that are applicable to this service."""
        raise NotImplementedError

    @abstractproperty
    def log_location(self):
        """Location of the service's logs shown on the command line."""
        raise NotImplementedError

    def __init__(self, ansible_context):
        self.environment = ansible_context.environment
        self.ansible_context = ansible_context

    def run(self, action, host_pattern=None, process_pattern=None):
        if action == 'help':
            self.print_help()
            return 0
        elif action == 'logs':
            print("Logs can be found at:\n{}".format(self.log_location.format(env=self.environment.name)))
            return 0
        try:
            return self.execute_action(action, host_pattern, process_pattern)
        except NoHostsMatch:
            only = limit = ''
            if process_pattern:
                only = " '--only={}'".format(process_pattern)
            if host_pattern:
                limit = " '--limit={}'".format(host_pattern)

            puts(color_error("No '{}' hosts match{}{}".format(self.name, limit, only)))
            return 1

    @abstractmethod
    def execute_action(self, action, host_pattern=None, process_pattern=None):
        raise NotImplementedError

    def print_help(self):
        puts("Additional help for service '{}'".format(self.name))

        options = self.get_options()
        for name, options in options.items():
            puts("{}:".format(name))
            with indent():
                for option in options:
                    puts(option.name)
                    if option.sub_options:
                        with indent():
                            puts(', '.join(option.sub_options))

    def get_options(self):
        all_group_options = []
        for group in self.inventory_groups:
            sub_groups = [g.name for g in self.environment.inventory_manager.groups[group].child_groups]
            all_group_options.append(ServiceOption(group, sub_groups))

        options = OrderedDict()
        options["Inventory groups (use with '--limit')"] = all_group_options
        options["Hosts (use with '--limit')"] = [ServiceOption(host) for host in self.all_service_hosts]
        return options

    @property
    def all_service_hosts(self):
        """
        :return: set of hosts that are applicable to this service
        """
        pattern = ','.join(self.inventory_groups)
        return set([
            host.name for host in self.environment.inventory_manager.get_hosts(pattern)
        ])

    def _run_ansible_module(self, host_pattern, module, module_args):
        return run_ansible_module(
            self.ansible_context,
            host_pattern,
            module,
            module_args,
        )


class SubServicesMixin(metaclass=ABCMeta):
    @abstractproperty
    def managed_services(self):
        """
        :return: List of sub-services managed by this class. e.g. Celery workers, Pillowtop processes
        """
        raise NotImplementedError

    def get_options(self):
        options = super(SubServicesMixin, self).get_options()
        managed_services = self.managed_services
        if managed_services:
            options["Sub-services (use with --only)"] = [ServiceOption(service) for service in managed_services]
        return options


class SupervisorService(SubServicesMixin, ServiceBase):
    def execute_action(self, action, host_pattern=None, process_pattern=None):
        if host_pattern:
            self.environment.inventory_manager.subset(host_pattern)

        process_host_mapping = self._get_processes_by_host(process_pattern)

        if not process_host_mapping:
            raise NoHostsMatch

        all_processes_by_host = get_all_supervisor_processes_by_host(self.environment)
        process_host_mapping = optimize_process_operations(
            all_processes_by_host, process_host_mapping
        )

        non_zero_exits = []
        for hosts, processes in process_host_mapping.items():
            if action == 'status' and 'all' in processes:
                command = 'supervisorctl status'
            else:
                command = 'supervisorctl {} {}'.format(
                    action,
                    ' '.join(processes)
                )
            exit_code = self._run_ansible_module(
                ','.join(hosts),
                'shell',
                command
            )
            if exit_code != 0:
                non_zero_exits.append(exit_code)
        return non_zero_exits[0] if non_zero_exits else 0

    @abstractmethod
    def _get_processes_by_host(self, process_pattern=None):
        """
        Given the process pattern return the matching processes and hosts.

        :param process_pattern: process pattern from the args or None
        :return: dict mapping hostname -> [process name list]
        """
        raise NotImplementedError


def _service_status_helper(service_name):
    if any(service_name.startswith(prefix) for prefix in MONIT_MANAGED_SERVICES):
        return 'monit status {}'.format(service_name)

    return 'service {} status'.format(service_name)


def _ansible_module_helper(service_name):
    if any(service_name.startswith(prefix) for prefix in MONIT_MANAGED_SERVICES):
        return 'monit'

    return 'service'


class AnsibleService(ServiceBase):
    """Service that is controlled via the ansible 'service' module"""

    @property
    def service_name(self):
        """Override if different"""
        return self.name

    def execute_action(self, action, host_pattern=None, process_pattern=None):
        if host_pattern:
            self.environment.inventory_manager.subset(self.inventory_groups)
            hosts = self.environment.inventory_manager.get_hosts(host_pattern)
            if not hosts:
                raise NoHostsMatch

        host_pattern = host_pattern or ','.join(self.inventory_groups)

        if action == 'status':
            command = _service_status_helper(self.service_name)
            return self._run_ansible_module(host_pattern, 'shell', command)

        service_args = 'name={} state={}'.format(self.service_name, STATES[action])
        return self._run_ansible_module(host_pattern, _ansible_module_helper(self.service_name), service_args)


class MultiAnsibleService(SubServicesMixin, AnsibleService):
    """Service that is made up of multiple other services e.g. CouchDB2"""

    @abstractproperty
    def service_process_mapping(self):
        """
        Return a mapping of service names (as passed in by the user) to
        a tuple of ('linux_service_name', 'inventory_group1,inventory_group2')
        """
        raise NotImplementedError

    @property
    def inventory_groups(self):
        return [
            group
            for service, inventory_group in self.service_process_mapping.values()
            for group in inventory_group.split(',')
        ]

    @property
    def managed_services(self):
        return [name for name in self.service_process_mapping]

    def check_status(self, host_pattern=None, process_pattern=None):
        def _status(service_name, run_on):
            command = _service_status_helper(service_name)
            return self._run_ansible_module(run_on, 'shell', command)

        return self._run_action_on_hosts(_status, host_pattern, process_pattern)

    def execute_action(self, action, host_pattern=None, process_pattern=None):
        if action == 'status':
            return self.check_status(host_pattern, process_pattern)

        def _change_state(service_name, run_on, action=action):
            service_args = 'name={} state={}'.format(service_name, STATES[action])
            return self._run_ansible_module(run_on, _ansible_module_helper(service_name), service_args)

        return self._run_action_on_hosts(_change_state, host_pattern, process_pattern)

    def _run_action_on_hosts(self, action_fn, host_pattern, process_pattern):
        if host_pattern:
            self.environment.inventory_manager.subset(host_pattern)

        non_zero_exits = []
        ran = False
        for service, run_on in self._get_service_host_groups(process_pattern):
            hosts = self.environment.inventory_manager.get_hosts(run_on)
            run_on = ','.join([host.name for host in hosts]) if host_pattern else run_on
            if hosts:
                ran = True
                exit_code = action_fn(service, run_on)
                if exit_code != 0:
                    non_zero_exits.append(exit_code)

        if not ran:
            raise NoHostsMatch
        return non_zero_exits[0] if non_zero_exits else 0

    def _get_service_host_groups(self, process_pattern):
        service_groups = []
        if process_pattern:
            for name in process_pattern.split(','):
                service_groups.append(self.service_process_mapping[name])
        else:
            service_groups = list(self.service_process_mapping.values())
        return service_groups


class NoHostsMatch(Exception):
    pass


class Nginx(AnsibleService):
    name = 'nginx'
    inventory_groups = ['proxy']
    log_location = '/home/cchq/www/{env}/log/{env}_commcare-nginx_error.log\n' \
                   '/home/cchq/www/{env}/log/{env}_commcare-nginx_access.log'


class ElasticsearchClusterMixin:
    """The Elasticsearch cluster in inventory group ``cluster_group``

    Its settings come from the ``elasticsearch_*`` variables in public.yml,
    with the elasticsearch role's defaults.
    """
    cluster_group = 'elasticsearch'

    @property
    def inventory_groups(self):
        return [self.cluster_group]

    @property
    def cluster_settings(self):
        public_vars = self.environment.public_vars
        version = public_vars.get('elasticsearch_version', '<version>')
        return {
            'service_name': public_vars.get('elasticsearch_service_name', 'elasticsearch'),
            'data_dir': public_vars.get(
                'elasticsearch_data_dir', f'/opt/data/(ecrypt)/elasticsearch-{version}'),
        }

    @property
    def service_name(self):
        return self.cluster_settings['service_name']

    @property
    def rolling_restart_vars(self):
        return {}

    @property
    def log_location(self):
        return f"{self.cluster_settings['data_dir']}/logs"


class ElasticsearchNextClusterMixin(ElasticsearchClusterMixin):
    """The cluster beside the current one during an upgrade

    Its settings come from the ``elasticsearch_next`` dict in public.yml.
    """
    cluster_group = 'elasticsearch_next'

    @property
    def cluster_settings(self):
        settings = self.environment.public_vars.get('elasticsearch_next', {})
        version = settings.get('version', '<version>')
        return {
            'service_name': settings.get('service_name', 'elasticsearch_next'),
            'data_dir': f'/opt/data/(ecrypt)/elasticsearch-{version}',
        }

    @property
    def rolling_restart_vars(self):
        return {'elasticsearch_cluster_group': self.cluster_group}


class ElasticsearchClassic(ElasticsearchClusterMixin, AnsibleService):
    name = 'elasticsearch-classic'


class Elasticsearch(ElasticsearchClusterMixin, ServiceBase):
    name = 'elasticsearch'
    classic_service = ElasticsearchClassic
    stops_pillows = True

    def execute_action(self, action, host_pattern=None, process_pattern=None):
        if action == 'status':
            es = self.classic_service(self.ansible_context)
            return es.execute_action(action, host_pattern, process_pattern)
        else:
            pillows = "pillows and " if self.stops_pillows else ""
            if not ask(
                    f"This function does more than stop and start the {self.service_name} service. "
                    f"For that, use {self.classic_service.name}."
                    f"\nStop will: stop {pillows}es, and kill -9 if any processes still exist "
                    "after a period of time. "
                    f"\nStart will start {pillows}elasticsearch "
                    "\nRestart is a stop followed by a start.\n Continue?", strict=False):
                return 0  # exit code
            if action == 'stop':
                self._act_on_pillows(action='stop')
                self._run_rolling_restart_yml(tags='action_stop', limit=host_pattern)
            elif action == 'start':
                self._run_rolling_restart_yml(tags='action_start', limit=host_pattern)
                self._act_on_pillows(action='start')
            elif action == 'restart':
                self._act_on_pillows(action='stop')
                self._run_rolling_restart_yml(tags='action_stop,action_start', limit=host_pattern)
                self._act_on_pillows(action='start')

    def _act_on_pillows(self, action):
        # Used to stop or start pillows
        if not self.stops_pillows:
            return
        service = Pillowtop(AnsibleContext(None, self.environment))
        exit_code = service.run(action=action)
        if not exit_code == 0:
            print("ERROR while trying to {} pillows. Exiting.".format(action))
            sys.exit(1)

    def _run_rolling_restart_yml(self, tags, limit):
        from commcare_cloud.commands.ansible.ansible_playbook import (
            run_ansible_playbook,
        )
        extra_args = ['--tags={}'.format(tags)]
        if limit:
            extra_args.extend(['--limit={}'.format(limit)])
        for name, value in self.rolling_restart_vars.items():
            extra_args.extend(['-e', f'{name}={value}'])
        run_ansible_playbook(playbook='es_rolling_restart.yml',
                             ansible_context=AnsibleContext(None, self.environment),
                             unknown_args=extra_args,
                             skip_check=True, quiet=True)


class ElasticsearchNextClassic(ElasticsearchNextClusterMixin, AnsibleService):
    name = 'elasticsearch-next-classic'


class ElasticsearchNext(ElasticsearchNextClusterMixin, Elasticsearch):
    """The next cluster

    Its restart leaves pillows running, so the current cluster stays up to
    date. HQ's writes to the next cluster fail while it is down.
    """
    name = 'elasticsearch-next'
    classic_service = ElasticsearchNextClassic
    stops_pillows = False


class Couchdb2(MultiAnsibleService):
    name = 'couchdb2'
    service_process_mapping = {
        'couchdb2': ('couchdb2', 'couchdb2'),
        'nginx': ('nginx', 'couchdb2_proxy'),
        'haproxy': ('haproxy', 'couchdb2_proxy'),
    }
    log_location = '/usr/local/couchdb2/couchdb/var/log/'


class Redis(AnsibleService):
    name = 'redis'
    inventory_groups = ['redis']
    service_name = 'redis-server'
    log_location = '/var/log/syslog'


class Kafka(MultiAnsibleService):
    name = 'kafka'
    service_process_mapping = {
        'kafka': ('kafka-server', 'kafka'),
        'zookeeper': ('zookeeper-server', 'zookeeper')
    }
    log_location = '/opt/kafka/logs/'

    def execute_action(self, action, host_pattern=None, process_pattern=None):
        if action != 'restart':
            return super().execute_action(action, host_pattern, process_pattern)
        # ZooKeeper restarts all nodes at once; Kafka brokers restart one at a time
        services = process_pattern.split(',') if process_pattern else list(self.service_process_mapping)
        exit_code = 0
        if 'zookeeper' in services:
            exit_code = super().execute_action(action, host_pattern, 'zookeeper')
        if exit_code == 0 and 'kafka' in services:
            exit_code = _rolling_restart_kafka(self.environment, host_pattern)
        return exit_code


def _rolling_restart_kafka(environment, limit):
    from commcare_cloud.commands.ansible.ansible_playbook import (
        run_ansible_playbook,
    )
    return run_ansible_playbook(
        playbook='kafka_rolling_restart.yml',
        ansible_context=AnsibleContext(None, environment),
        limit=limit,
        skip_check=True,
        quiet=True,
    )


class Postgresql(MultiAnsibleService):
    name = 'postgresql'
    log_location = 'Postgres: /opt/data/postgresql/<version>/main/pg_log\n' \
                   'Pgbouncer: /var/log/postgresql/pgbouncer.log'

    @property
    def service_process_mapping(self):
        pg_version = self.environment.postgresql_config.postgres_override.postgresql_version
        return {
            'postgresql': ("postgresql_{}".format(pg_version), 'postgresql,pg_standby,!remote_postgresql'),
            'pgbouncer': ('pgbouncer', 'postgresql,pg_standby,!remote_postgresql')
        }


class SingleSupervisorService(SupervisorService):
    """Single service that is managed by supervisor"""
    managed_services = []

    @abstractproperty
    def supervisor_process_name(self):
        """Supervisor process name for this service"""
        raise NotImplementedError

    def _get_processes_by_host(self, process_pattern=None):
        if not self.all_service_hosts:
            raise NoHostsMatch

        return {
            host: [self.supervisor_process_name]
            for host in self.all_service_hosts
        }


class CommCare(SingleSupervisorService):
    name = 'commcare'
    inventory_groups = COMMCARE_INVENTORY_GROUPS
    log_location = '/home/cchq/www/{env}/log/django.log'

    @property
    def supervisor_process_name(self):
        return 'all'

    def run(self, action, host_pattern=None, process_pattern=None):
        if action == 'restart':
            if process_pattern:
                raise NotImplementedError("restart --only=... is not supported")
            if not ask(f'Are you sure you want to restart the services on {self.environment.name}?'):
                return 0
            return _restart_commcare_services(self.environment, host_pattern)
        return super().run(action, host_pattern=host_pattern, process_pattern=process_pattern)


class Webworker(SingleSupervisorService):
    name = 'webworker'
    inventory_groups = ['webworkers']
    log_location = 'Regular logger: /home/cchq/www/{env}/log/<host>-commcarehq.django.log\n' \
                   'Accounting logger: /home/cchq/www/{env}/log/<host>-commcarehq.accounting.log'

    @property
    def supervisor_process_name(self):
        return get_django_webworker_name(self.environment)

    def run(self, action, host_pattern=None, process_pattern=None):
        if action == 'restart':
            if process_pattern:
                raise NotImplementedError("restart --only=... is not supported")
            return _restart_webworker_services(self.environment, host_pattern)
        return super().run(action, host_pattern=host_pattern, process_pattern=process_pattern)


def _restart_commcare_services(environment, limit):
    from commcare_cloud.commands.ansible.ansible_playbook import (
        run_ansible_playbook,
    )
    return run_ansible_playbook(
        playbook='restart_commcare_services.yml',
        ansible_context=AnsibleContext(None, environment),
        limit=limit,
        skip_check=True,
        quiet=True,
    )


def _restart_webworker_services(environment, limit):
    from commcare_cloud.commands.ansible.ansible_playbook import (
        run_ansible_playbook,
    )

    return run_ansible_playbook(
        playbook='restart_webworker_services.yml',
        ansible_context=AnsibleContext(None, environment),
        limit=limit,
        skip_check=True,
        quiet=True,
    )


class Formplayer(SingleSupervisorService):
    name = 'formplayer'
    inventory_groups = ['formplayer']
    log_location = '/home/cchq/www/{env}/log/formplayer-spring.log'

    @property
    def supervisor_process_name(self):
        return get_formplayer_spring_instance_name(self.environment)


class Celery(SupervisorService):
    name = 'celery'
    inventory_groups = ['celery']
    log_location = '/home/cchq/www/{env}/log/celery_*.log'

    def _get_processes_by_host(self, process_pattern=None):
        return get_processes_by_host(
            self.all_service_hosts,
            get_celery_workers(self.environment),
            process_pattern
        )

    @property
    def managed_services(self):
        return get_managed_service_options(get_celery_workers(self.environment))


class Pillowtop(SupervisorService):
    name = 'pillowtop'
    inventory_groups = ['pillowtop']
    log_location = '/home/cchq/www/{env}/log/pillowtop-<pillow_name>-<num_process>.log'

    @property
    def managed_services(self):
        return get_managed_service_options(get_pillowtop_processes(self.environment))

    def _get_processes_by_host(self, process_pattern=None):
        return get_processes_by_host(
            self.all_service_hosts,
            get_pillowtop_processes(self.environment),
            process_pattern
        )


def get_managed_service_options(process_descriptors):
    """
    :param process_descriptors: List of ``ProcessDescriptor`` tuples
    :return:
    """
    options = defaultdict(set)
    for host, short_name, number, full_name in process_descriptors:
        options[short_name].add(number)
    return sorted([
        '{}{}'.format(name, ':[0-{}]'.format(max(numbers)) if len(numbers) > 1 else '')
        for name, numbers in options.items()
    ])


class ProcessMatcher(object):
    """Test a ``ProcessDescriptor`` for matching name and number combination."""
    def __init__(self, name, number=None):
        self.name = name
        self.number = number

    def __call__(self, process_descriptor):
        return (
            process_descriptor.short_name == self.name
            and (self.number is None or process_descriptor.number == self.number)
        )


def get_processes_by_host(all_hosts, process_descriptors, process_pattern=None):
    """
    :param all_hosts: Filtered list of host names that should be considered.
    :param process_descriptors: List of ``ProcessDescriptor`` tuples
    :param process_pattern: Pattern to use to match processes against.
    :return: dict mapping tuple(hostname1,hostname2,...) -> [process name list]
    """
    matchers = []
    if process_pattern:
        for pattern in process_pattern.split(','):
            if ':' in pattern:
                name, num = pattern.split(':')
                matchers.append(ProcessMatcher(name, int(num)))
            else:
                matchers.append(ProcessMatcher(pattern))

    processes_by_host = defaultdict(set)
    for pd in process_descriptors:
        matches_pattern = not matchers or any(matcher(pd) for matcher in matchers)
        if pd.host in all_hosts and matches_pattern:
            processes_by_host[pd.host].add(pd.full_name)

    return {
        host: list(p) for host, p in processes_by_host.items()
    }


def optimize_process_operations(all_processes_by_host, process_host_mapping):
    """Optimize supervisor commands to allow running commands in parallel.
    Finds hosts where ALL supervisor processes will be operated on and groups
    them together.

    :returns: mapping (host tuple): list(process names)
    """
    processes_by_host = {}

    for host, processes in process_host_mapping.items():
        all_processes = all_processes_by_host[host]
        if not (set(all_processes) - set(processes)):
            processes_by_host[host] = ['all']
        else:
            processes_by_host[host] = processes

    processes_by_hosts = {}
    # group hosts together so we do less calls to ansible
    items = sorted(processes_by_host.items(), key=lambda hp: hp[1])
    for processes, group in groupby(items, key=lambda hp: hp[1]):
        hosts = tuple(sorted([host_processes[0] for host_processes in group]))
        processes_by_hosts[hosts] = processes

    return processes_by_hosts


SERVICES = [
    Postgresql,
    Nginx,
    Couchdb2,
    Elasticsearch,
    ElasticsearchClassic,
    ElasticsearchNext,
    ElasticsearchNextClassic,
    Redis,
    Kafka,
    Webworker,
    Formplayer,
    Celery,
    CommCare,
    Pillowtop,
]

SERVICE_NAMES = sorted([
    service.name for service in SERVICES
])

SERVICES_BY_NAME = {
    service.name: service for service in SERVICES
}


def validate_pattern(pattern):
    match = re.match(r'^[\w_-]+(:[\d]+)?(?:,[\w_-]+(:[\d]+)?)*$', pattern)
    if not match:
        raise ValueError
    return pattern


class Service(CommandBase):
    command = 'service'
    # todo: auto-generate tables of service => subservices
    help = """
    Manage services.

    Example:

    ```
    cchq <env> service postgresql status
    cchq <env> service celery help
    cchq <env> service celery logs
    cchq <env> service celery restart --limit <host>
    cchq <env> service celery restart --only <queue-name>,<queue-name>:<queue_num>
    cchq <env> service pillowtop restart --limit <host> --only <pillow-name>
    ```

    Services are grouped together to form conceptual service groups.
    Thus the `postgresql` service group applies to both the `postgresql`
    service and the `pgbouncer` service. We'll call the actual services
    "subservices" here.
    """

    arguments = (
        Argument('services', nargs="+", choices=SERVICE_NAMES, help="""
        The name of the service group(s) to apply the action to.
        There is a preset list of service groups that are supported.
        More than one service may be supplied as separate arguments in a row.
        """),
        Argument('action', choices=ACTIONS, help="""
        Action can be `status`, `start`, `stop`, `restart`, or `logs`.
        This action is applied to every matching service.
        """),
        Argument('--limit', help=(
            "Restrict the hosts to run the command on."
            "\nUse 'help' action to list all options."
        ), include_in_docs=False),
        Argument('--only', type=validate_pattern, dest='process_pattern', help=(
            "Sub-service name to limit action to."
            "\nFormat as 'name' or 'name:number'."
            "\nUse 'help' action to list all options."
        )),
    )

    def run(self, args, unknown_args):
        services = [
            SERVICES_BY_NAME[name]
            for name in args.services
        ]

        ansible_context = AnsibleContext(args)
        non_zero_exits = []
        for service_cls in services:
            service = service_cls(ansible_context)
            exit_code = service.run(args.action, args.limit, args.process_pattern)
            if exit_code != 0:
                non_zero_exits.append(exit_code)
        return non_zero_exits[0] if non_zero_exits else 0
