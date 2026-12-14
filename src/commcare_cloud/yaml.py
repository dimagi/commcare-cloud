from pathlib import Path

from ansible.parsing.utils.yaml import from_yaml


def read_yaml_file(path):
    # ansible-core 2.19+ tags loaded values with an Origin that
    # requires an absolute path; a relative one raises RuntimeError.
    path = Path(path).absolute()
    return from_yaml(path.read_text(encoding='utf-8'), file_name=str(path))
