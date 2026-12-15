from commcare_cloud.colors import color_notice
from commcare_cloud.commands.command_base import CommandBase
from commcare_cloud.textui import puts


class Install(CommandBase):
    command = 'install'
    help = "Obsolete: does nothing. `uv sync` installs Ansible Galaxy roles and collections."

    def make_parser(self):
        pass

    def run(self, args, unknown_args):
        puts(color_notice(
            "manage-commcare-cloud install is obsolete and does nothing. "
            "`uv sync` installs Ansible Galaxy roles and collections."))
        return 0
