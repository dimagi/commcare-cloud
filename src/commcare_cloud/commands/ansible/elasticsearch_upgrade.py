"""Checks that an environment has finished the Elasticsearch 9 upgrade

``deploy-stack`` and ``update-config`` warn about an environment that hasn't
finished changelogs 0105 and 0106, and refuse to run after the deadline.
"""
from datetime import date

from commcare_cloud.colors import color_error, color_warning
from commcare_cloud.environment.paths import get_role_defaults

# PLACEHOLDER: the deadline announced on the forum, as a datetime.date. Until
# it is set, the checks only warn.
ES9_UPGRADE_DEADLINE = None

CHANGELOG_URL = "https://commcare-cloud.readthedocs.io/en/latest/changelog"
UPGRADE_URL = f"{CHANGELOG_URL}/0105-upgrade-to-elasticsearch-9.html"
FINISH_URL = f"{CHANGELOG_URL}/0106-finish-elasticsearch-9-upgrade.html"


def get_upgrade_problems(environment):
    """Ways the environment differs from a finished Elasticsearch 9 upgrade"""
    if not environment.groups.get('elasticsearch'):
        return []
    public_vars = environment.public_vars
    problems = []
    version = str(public_vars.get(
        'elasticsearch_version', get_role_defaults('elasticsearch')['elasticsearch_version']))
    if int(version.split('.')[0]) < 9:
        problems.append(
            f"elasticsearch_version is {version}. "
            f"Upgrade to Elasticsearch 9: see {UPGRADE_URL}")
    if 'elasticsearch_next' in public_vars or environment.groups.get('elasticsearch_next'):
        problems.append(
            "elasticsearch_next is still configured. "
            f"Finish the Elasticsearch 9 upgrade: see {FINISH_URL}")
    return problems


def check_upgrade(environment, today=None):
    """Print what is left of the upgrade

    :returns: False if the command must not run, because the deadline has passed.
    """
    problems = get_upgrade_problems(environment)
    if not problems:
        return True
    today = today or date.today()
    past_deadline = ES9_UPGRADE_DEADLINE is not None and today > ES9_UPGRADE_DEADLINE
    color = color_error if past_deadline else color_warning
    for problem in problems:
        print(color(problem))
    if past_deadline:
        print(color_error(
            f"The deadline for the Elasticsearch 9 upgrade was {ES9_UPGRADE_DEADLINE}. "
            "Finish it before running this command."))
    elif ES9_UPGRADE_DEADLINE is not None:
        print(color_warning(f"The deadline for the Elasticsearch 9 upgrade is {ES9_UPGRADE_DEADLINE}."))
    return not past_deadline
