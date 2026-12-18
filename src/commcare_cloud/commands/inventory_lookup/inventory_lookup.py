import os
import shlex
import socket
import subprocess
import sys
from inspect import isfunction

from commcare_cloud.cli_utils import print_command, ask
from commcare_cloud.commands.command_base import Argument, CommandBase
from commcare_cloud.environment.main import get_environment
from commcare_cloud.textui import puts
from commcare_cloud.user_utils import get_ssh_username
from ..ansible.helpers import get_default_ssh_options_as_cmd_parts
from ..terraform.aws import aws_sign_in, is_aws_env, is_ec2_instance_in_account, \
    is_session_manager_plugin_installed
from ...alias import commcare_cloud

from ...colors import color_error, color_notice, color_link
from .getinventory import get_server_address, split_host_group


class Lookup(CommandBase):
    command = 'lookup'
    help = """
    Lookup remote hostname or IP address
    """
    SERVER_HELP = """
        Server name/group: postgresql, proxy, webworkers, ... The server
        name/group may be prefixed with 'username@' to login as a
        specific user and may be terminated with '[<n>]' to choose one of
        multiple servers if there is more than one in the group. For
        example: webworkers[0] will pick the first webworker.

        Use '-' for default (django_manage[0])
    """
    arguments = (
        Argument("server", nargs="?", help=SERVER_HELP),
    )

    def lookup_server_address(self, args, allow_multiple=False):
        try:
            return lookup_server_address(args.env_name, args.server, allow_multiple=allow_multiple)
        except Exception as e:
            self.parser.error("\n" + str(e))

    def run(self, args, unknown_args):
        if unknown_args:
            sys.stderr.write(
                "Ignoring extra argument(s): {}\n".format(unknown_args)
            )
        print(self.lookup_server_address(args, allow_multiple=True))


def lookup_server_address(env_name, server, allow_multiple=False):
    return get_server_address(env_name, server or "all", allow_multiple=allow_multiple)


class _Ssh(Lookup):

    arguments = (
        Argument("server", help=Lookup.SERVER_HELP),
        Argument("--quiet", action='store_true', default=False, help="""
            Don't output the command to be run.
        """),
    )

    def run(self, args, ssh_args, env_vars=None):
        if args.server == '-':
            args.server = 'django_manage[0]'
        user, host, port = self.get_address_tuple(args)
        # NOTE in the case of AWS SSM the `host` value (which is an IP
        # address at time of writing) has no meaning other than to
        # link the host key with the correct entry in the known_hosts
        # file. This could be simplified if lookup_server_address()
        # returned an EC2 instance id rather than an IP address and AWS
        # known_hosts files had instance ids. The --target option of the
        # SSM proxy command could also use `%h` rather than hard-coding
        # the EC2 instance id there.
        address = f"{user}@{host}"
        if port:
            ssh_args = ['-p', port] + ssh_args
        cmd_parts = self.assemble_command(address, args, ssh_args)
        cmd = ' '.join(shlex.quote(arg) for arg in cmd_parts)
        if not args.quiet:
            print_command(cmd)
        try:
            return subprocess.call(cmd_parts, **({'env': env_vars} if env_vars else {}))
        except KeyboardInterrupt:
            return 1

    def get_address_tuple(self, args):
        address = self.lookup_server_address(args)
        if ':' in address:
            address, port = address.split(':')
        else:
            port = None
        if '@' in address:
            username, host = address.split('@', 1)
        else:
            username = None
            host = address
        user = get_ssh_username(host, args.env_name, requested_username=username)
        return user, host, port

    def assemble_command(self, address, args, ssh_args):
        return [self.command, address, '-t'] + ssh_args


class Ssh(_Ssh):
    command = 'ssh'
    help = """
    Connect to a remote host with ssh.

    This will also automatically add the ssh argument `-A`
    when `<server>` is `control`.

    All trailing arguments are passed directly to `ssh`.
    """

    INSTALL_SSM = (
        'https://docs.aws.amazon.com/systems-manager/latest/'
        'userguide/session-manager-working-with-install-plugin.html'
    )

    run_setup_on_control_by_default = False

    def run(self, args, ssh_args):
        environment = get_environment(args.env_name)
        aws_ssm_target = None
        env_vars = None

        if 'control' in split_host_group(args.server).group and '-A' not in ssh_args:
            # Always include ssh agent forwarding on control machine
            ssh_args = ['-A'] + ssh_args

        if self.should_use_ssm(environment):
            if not is_session_manager_plugin_installed():
                puts(color_error(
                    "Before you can use AWS SSM to connect, you "
                    "must install the AWS session-manager-plugin"
                ))
                puts(
                    f"{color_notice('See ')}{color_link(self.INSTALL_SSM)}"
                    f"{color_notice(' for instructions.')}"
                )
                return -1
            _, host, _ = self.get_address_tuple(args)
            aws_ssm_target = environment.get_host_vars(host)['ec2_instance_id']
            env_vars = os.environ.copy()
            env_vars.update({'AWS_PROFILE': aws_sign_in(environment)})

        ssh_args = get_default_ssh_options_as_cmd_parts(
            environment,
            original_ssh_args=ssh_args,
            aws_ssm_target=aws_ssm_target,
        ) + ssh_args
        return super(Ssh, self).run(args, ssh_args, env_vars=env_vars)

    def should_use_ssm(self, environment):
        return (
            is_aws_env(environment)
            and not is_ec2_instance_in_account(environment.aws_config.sso_config.sso_account_id)
        )


class Scp(Ssh):
    command = 'scp'
    help = """
    Copy file(s) over SSH.

    If a remote host is not specified in either the `source` or
    `target`, the `source` host defaults to `django_manage[0]`.

    Examples:

    Copy remote `django_manage` file to local current directory
    ```
    cchq <env> scp /tmp/file.txt .
    ```

    Copy remote .txt files to local /texts/ directory
    ```
    cchq <env> scp webworkers[0]:'/tmp/*.txt' /texts/
    ```

    Copy local file to remote path
    ```
    cchq <env> scp file.txt control:/tmp/other.txt
    ```

    Limitations:

    - Multiple `source` arguments are not supported.
    - File paths do not auto-complete.
    - Unlike normal `scp`, options with values are most easily passed
      after the `target` argument.
    - `scp://` URIs are not supported.
    - Copy from remote to remote is not supported.
    - Probably many more.
    """

    arguments = (
        Argument("source", help="""
            Local pathname or remote host with optional path in the form [user@]host:[path].
        """),
        Argument("target", help="""
            Local pathname or remote host with optional path in the form [user@]host:[path].
        """),
        Argument("--quiet", action='store_true', default=False, help="""
            Don't output the command to be run.
        """),
    )

    def run(self, args, ssh_args, env_vars=None):
        if ":" in args.source and ":" in args.target:
            sys.exit("Remote to remote copy not implemented")
        self.remote_source = True
        if ":" in args.source:
            args.server, args.source = args.source.split(":", 1)
        elif ":" in args.target:
            self.remote_source = False
            args.server, args.target = args.target.split(":", 1)
        else:
            args.server = 'django_manage[0]'
        return super().run(args, ssh_args)

    def assemble_command(self, address, args, ssh_args):
        if self.remote_source:
            scp_args = [address + ":" + args.source, args.target]
        else:
            scp_args = [args.source, address + ":" + args.target]
        return [self.command] + ssh_args + scp_args


class Rsync(Ssh):
    command = 'rsync'
    help = """
    Copy file(s) over SSH with the ability to resume if disconnected.

    By default, the following rsync options are used:
    - archive: preserve file structure, symlinks, etc
    - progress: shows progress
    - partial: keep partially transferred files if disrupted
    - append-verify: append to partially trasnferred files and verify checksum once complete

    If a remote host is not specified in either the `source` or
    `target`, the `source` host defaults to `django_manage[0]`.

    Examples:

    Copy remote `django_manage` file to local current directory
    ```
    cchq <env> rsync /tmp/file.txt .
    ```

    Copy remote .txt files to local /texts/ directory
    ```
    cchq <env> rsync webworkers[0]:'/tmp/*.txt' /texts/
    ```

    Copy local file to remote path
    ```
    cchq <env> rsync file.txt control:/tmp/other.txt
    ```

    Limitations:

    - Multiple `source` arguments are not supported.
    - File paths do not auto-complete.
    - Unlike normal `rsync`, options with values are most easily passed
      after the `target` argument.
    - Copy from remote to remote is not supported.
    - Probably many more.
    """

    arguments = (
        Argument("source", help="""
            Local pathname or remote host with optional path in the form [user@]host:[path].
        """),
        Argument("target", help="""
            Local pathname or remote host with optional path in the form [user@]host:[path].
        """),
        Argument("--quiet", action='store_true', default=False, help="""
            Don't output the command to be run.
        """),
    )

    def run(self, args, ssh_args, env_vars=None):
        if ":" in args.source and ":" in args.target:
            sys.exit("Remote to remote copy not implemented")
        self.remote_source = True
        if ":" in args.source:
            args.server, args.source = args.source.split(":", 1)
        elif ":" in args.target:
            self.remote_source = False
            args.server, args.target = args.target.split(":", 1)
        else:
            args.server = 'django_manage[0]'
        return super().run(args, ssh_args)

    def assemble_command(self, address, args, ssh_args):
        # the entire ssh cmd needs to be passed in with the -e arg for rsync
        ssh_cmd = "ssh " + " ".join(shlex.quote(a) for a in ssh_args)
        rsync_args = ["-e", ssh_cmd, "--archive", "--progress", "--partial", "--append-verify"]
        if self.remote_source:
            rsync_args += [address + ":" + args.source, args.target]
        else:
            rsync_args += [args.source, address + ":" + args.target]
        return [self.command] + rsync_args


class Tmux(_Ssh):
    command = 'tmux'
    help = """
    Connect to a remote host with ssh and open a tmux session.

    Example:

    Rejoin last open tmux window.

    ```
    commcare-cloud <env> tmux -
    ```
    """

    run_setup_on_control_by_default = False

    arguments = _Ssh.arguments + (
        Argument('remote_command', nargs='?', help="""
            Command to run in the tmux.
            If a command is specified, then it will always run in a new window.
            If a command is *not* specified, then it will rejoin the most
            recently visited tmux window; only if there are no currently open
            tmux windows will a new one be opened.
        """),
    )

    def run(self, args, ssh_args):
        environment = get_environment(args.env_name)
        public_vars = environment.public_vars
        # the default 'cchq' is redundant with ansible/group_vars/all.yml
        cchq_user = public_vars.get('cchq_user', 'cchq')
        # Name tabs like "droberts (2018-04-13)"
        window_name_expression = '"`whoami` (`date +%Y-%m-%d`)"'
        if args.remote_command:
            # add bash as second command to keep tmux open after command exits
            remote_command = shlex.quote('{} ; bash'.format(args.remote_command))
            ssh_args = [
                r'tmux attach \; new-window -n {window_name} {remote_command} '
                r'|| tmux new -n {window_name} {remote_command}'
                .format(
                    remote_command="sudo -iu {} -- sh -c {}".format(cchq_user, remote_command),
                    window_name=window_name_expression,
                )
            ] + ssh_args
        else:
            ssh_args = [
                'tmux attach || tmux new -n {window_name} sudo -iu {cchq_user} '
                .format(cchq_user=cchq_user, window_name=window_name_expression)
            ]
        return Ssh(self.parser).run(args, ssh_args)


class DjangoManage(CommandBase):
    command = 'django-manage'
    help = """
    Run a django management command.

    `commcare-cloud <env> django-manage ...`
    runs `./manage.py ...` on the first django_manage machine of <env> or
    server you specify.
    Omit <command> to see a full list of possible commands.

    Example:

    To open a django shell in a tmux window using the `2018-04-13_18.16` release.

    ```
    commcare-cloud <env> django-manage --tmux --release 2018-04-13_18.16 shell
    ```

    To do this on a specific server

    ```
    commcare-cloud <env> django-manage --tmux shell --server web0
    ```
    """

    run_setup_on_control_by_default = False

    arguments = (
        Argument('--tmux', action='store_true', default=False, help="""
            If this option is included, the management command will be
            run in a new tmux window under the `cchq` user. You may then exit using
            the customary tmux command `^b` `d`, and resume the session later.
            This is especially useful for long-running commands.

            The tmux session will be unique to your user. If you want to be able to share
            your session with other users, create the tmux session manually on the machine
            under a shared user account.
        """),
        Argument('--server', help="""
            Server to run management command on.
            Defaults to first server under django_manage inventory group
        """, default='django_manage[0]'),
        Argument('--release', help="""
            Name of release to run under.
            E.g. '2018-04-13_18.16'.
            If none is specified, the `current` release will be used.
        """),
        Argument('--tee', dest='tee_file', help="""
            Tee output to the screen and to this file on the remote machine
        """),
        Argument("--quiet", action='store_true', default=False, help="""
            Don't output the command to be run.
        """),
    )

    def run(self, args, manage_args):
        environment = get_environment(args.env_name)
        if args.release:
            environment.release_name = args.release
            code_dir = environment.remote_conf.code_source
        else:
            code_dir = environment.remote_conf.code_current

        def _get_ssh_args(remote_command):
            return ['sudo -iu {cchq_user} bash -c {remote_command}'.format(
                cchq_user=environment.remote_conf.cchq_user,
                remote_command=shlex.quote(remote_command),
            )]

        if args.tee_file:
            rc = Ssh(self.parser).run(args, _get_ssh_args(
                'cd {code_dir}; [[ -f {tee_file} ]]'
                .format(code_dir=code_dir, tee_file=shlex.quote(args.tee_file))
            ))
            if rc in (0, 1):
                file_already_exists = (rc == 0)
            else:
                return rc

            if file_already_exists:
                puts(color_error("Refusing to --tee to a file that already exists ({})".format(args.tee_file)))
                return 1

            tee_file_cmd = ' | tee {}'.format(shlex.quote(args.tee_file))
        else:
            tee_file_cmd = ''

        sh_args = ' '.join(shlex.quote(arg) for arg in manage_args)
        command = f'cd {code_dir}; python_env/bin/python manage.py {sh_args}{tee_file_cmd}'
        if args.tmux:
            args.remote_command = command
            return Tmux(self.parser).run(args, [])
        else:
            ssh_args = _get_ssh_args(command)
            return Ssh(self.parser).run(args, ssh_args)


class ForwardPort(CommandBase):
    command = 'forward-port'
    help = """
    Port forward to access a remote admin console
    """
    # service: (host, port, url path); host and port may be functions of the environment
    _SERVICES = {
        'couch': ('couchdb2_proxy[0]', 25984, '/_utils/'),
        'elasticsearch': (
            'elasticsearch[0]',
            lambda env: env.public_vars.get('elasticsearch_http_port', 9200),
            '/',
        ),
        'elasticsearch-next': (
            'elasticsearch_next[0]',
            lambda env: env.public_vars.get('elasticsearch_next', {}).get('http_port', 9200),
            '/',
        ),
        'flower': (lambda env: ForwardPort.get_flower_machine(env), 5555, '/'),
    }

    arguments = (
        Argument('service', choices=_SERVICES.keys(), help=f"""
            The remote service to port forward. Must be one of {','.join(sorted(_SERVICES.keys()))}.
        """),
    )

    def run(self, args, unknown_args):
        environment = get_environment(args.env_name)
        nice_name = environment.terraform_config.account_alias
        remote_host_key, remote_port, url_path = self.get_service(environment, args.service)
        loopback_address = f'127.0.{environment.terraform_config.vpc_begin_range}'
        remote_host = lookup_server_address(args.env_name, remote_host_key)
        local_port = self.get_random_available_port()

        while not self.is_loopback_address_set_up(loopback_address):
            puts(color_error('To make this work you will need to run set up a '
                             'special loopback address on your local machine:'))
            puts(color_notice(f'  - Mac: Run `sudo ifconfig lo0 alias {loopback_address}`.'))
            puts(color_notice(f'  - Linux: Run `sudo ip addr add {loopback_address}/8 dev lo`.'))
            if not ask("Follow the instructions above or type n to exit. Ready to continue?"):
                return -1
            puts()

        while not self.is_etc_hosts_alias_set_up(loopback_address, nice_name):
            puts(color_error('Okay, now the last step is to set up a special alias in your /etc/hosts:'))
            puts(color_notice('  - Edit /etc/hosts (e.g. `sudo vim /etc/hosts`) and add '
                              f'the line `{loopback_address} {nice_name}` to it.'))
            if not ask("Follow the instructions above or type n to exit. Ready to continue?"):
                return -1
            puts()

        puts(color_notice(f'You should now be able to reach {args.env_name} {args.service} '
                          f'at {color_link(f"http://{nice_name}:{local_port}{url_path}")}.'))
        puts('Interrupt with ^C to stop port-forwarding and exit.')
        puts()
        try:
            return commcare_cloud(args.env_name, 'ssh', 'control', '-NL',
                                  f'{loopback_address}:{local_port}:{remote_host}:{remote_port}')
        except KeyboardInterrupt:
            puts()
            puts('Connection closed.')
            # ^C this is how we expect the user to terminate this command, so no need to print a stacktrace
            return 0

    @classmethod
    def get_service(cls, environment, service):
        return tuple(
            value(environment) if isfunction(value) else value
            for value in cls._SERVICES[service]
        )

    @staticmethod
    def is_loopback_address_set_up(loopback_address):
        try:
            # Use either ifconfig or ip, whichever is available
            subprocess.check_output(f'ping -c 1 -W 1 {shlex.quote(loopback_address)}', shell=True)
        except subprocess.CalledProcessError:
            return False
        else:
            return True

    @staticmethod
    def is_etc_hosts_alias_set_up(loopback_address, nice_name):
        try:
            resolved = socket.gethostbyname(nice_name)
        except socket.gaierror:
            return False
        else:
            return resolved == loopback_address

    @staticmethod
    def get_random_available_port():
        try:
            tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            tcp.bind(('', 0))
            addr, port = tcp.getsockname()
            return port
        finally:
            tcp.close()

    @staticmethod
    def get_flower_machine(env):
        return next(
            celery_host
            for celery_host, celery_options_by_queue in env.app_processes_config.celery_processes.items()
            if 'flower' in celery_options_by_queue
        )
