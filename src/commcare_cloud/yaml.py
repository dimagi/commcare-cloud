from pathlib import Path

from ansible.parsing.utils.yaml import from_yaml
from ansible.parsing.yaml.dumper import AnsibleDumper
from ansible.utils.unsafe_proxy import AnsibleUnsafeText


def represent_unsafe_unicode(dumper, data):
    return dumper.represent_scalar('!unsafe', data)


class PreserveUnsafeDumper(AnsibleDumper):
    """YAML Dumper that preserves the '!unsafe' tag for unsafe values.

    See https://docs.ansible.com/ansible/latest/user_guide/playbooks_advanced_syntax.html#unsafe-or-raw-strings
    """
    pass


PreserveUnsafeDumper.add_representer(
    AnsibleUnsafeText,
    represent_unsafe_unicode,
)


def read_yaml_file(path):
    # ansible-core 2.19+ tags loaded values with an Origin that
    # requires an absolute path; a relative one raises RuntimeError.
    path = Path(path).absolute()
    return from_yaml(path.read_text(encoding='utf-8'), file_name=str(path))
