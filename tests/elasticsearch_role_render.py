"""Render the elasticsearch role's files as ``deploy-stack`` would write them.

Each scenario under ``tests/elasticsearch_role/`` has an ``inventory.ini`` and
an ``extra_vars.yml`` (public.yml plus the generated variables, which
commcare-cloud passes as extra vars). The plays in ``deploy_db.yml`` that apply
the elasticsearch role are loaded with Ansible's own playbook, inventory and
variable code. For every host, each template, copy and cron task of the role
that would run is rendered.

The output for one (play, host) pair maps the path on the host to its content.
Copied files (from the role's ``files/`` directory, or on the host) are named,
not repeated. Cron
tasks are rendered as the lines the cron module writes to
``/etc/cron.d/<cron_file>``.

This runs in a subprocess (see ``render_scenario``) because Ansible keeps
global state (config, plugin loader, CLI args) that must point at the ansible
directory being rendered.

``render_tasks`` similarly templates the arguments of every task in an ops
playbook (such as ``es_rolling_restart.yml``) for each host it runs on.

To regenerate the expected output of every scenario from the role in a
given ansible directory::

    python -m tests.elasticsearch_role_render --update [ANSIBLE_DIR]
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCENARIOS_DIR = Path(__file__).parent / "elasticsearch_role"
REPO_ANSIBLE_DIR = Path(__file__).parent.parent / "src" / "commcare_cloud" / "ansible"
ROLE = "elasticsearch"
TEMPLATING_ACTIONS = {"ansible.builtin.template", "template"}
COPY_ACTIONS = {"ansible.builtin.copy", "copy"}
CRON_ACTIONS = {"ansible.builtin.cron", "cron"}


def scenario_names():
    return sorted(p.name for p in SCENARIOS_DIR.iterdir() if (p / "inventory.ini").exists())


def render_scenario(name, ansible_dir=REPO_ANSIBLE_DIR):
    """Render a scenario in a subprocess

    :returns: ``{play_key: {host: {path: content}}}``, where ``play_key`` is
        the ``elasticsearch_cluster_group`` the play passes to the role
        (``elasticsearch`` when it passes none).
    """
    return _run_json("--json", name, str(ansible_dir))


def render_tasks(name, playbook, extra_vars=None, ansible_dir=REPO_ANSIBLE_DIR):
    """Template the arguments of a playbook's tasks in a subprocess

    :param extra_vars: added to the scenario's extra vars, like ``-e``.
    :returns: ``{host: [{"name": ..., "action": ..., "args": {...}, "loop": [...]}]}``
    """
    return _run_json("--tasks", name, str(ansible_dir), playbook, json.dumps(extra_vars or {}))


def _run_json(*args):
    result = subprocess.run(
        [sys.executable, "-m", "tests.elasticsearch_role_render", *args],
        cwd=Path(__file__).parent.parent,
        env={**os.environ, "ANSIBLE_LOG_PATH": "/dev/null", "PYTHONHASHSEED": "0"},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise AssertionError(f"rendering {args} failed:\n{result.stderr}")
    return json.loads(result.stdout)


def read_expected(name):
    """Read the expected output of a scenario, in the shape render_scenario returns"""
    expected = {}
    root = SCENARIOS_DIR / name / "expected"
    for path in sorted(root.rglob("*")):
        if path.is_file():
            play_key, host, *parts = path.relative_to(root).parts
            expected.setdefault(play_key, {}).setdefault(host, {})["/" + "/".join(parts)] = path.read_text()
    return expected


def write_expected(name, rendered):
    root = SCENARIOS_DIR / name / "expected"
    if root.exists():
        for path in sorted(root.rglob("*"), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
    for play_key, hosts in rendered.items():
        for host, files in hosts.items():
            for dest, content in files.items():
                path = root / play_key / host / dest.lstrip("/")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)


def _setup(name, ansible_dir, extra_vars=None):
    os.environ["ANSIBLE_CONFIG"] = os.path.join(ansible_dir, "ansible.cfg")
    from commcare_cloud.environment.paths import ANSIBLE_COLLECTIONS_PATH
    os.environ["ANSIBLE_COLLECTIONS_PATH"] = ANSIBLE_COLLECTIONS_PATH

    from ansible import context
    from ansible.inventory.group import Group
    from ansible.inventory.manager import InventoryManager
    from ansible.module_utils.common.collections import ImmutableDict
    from ansible.parsing.dataloader import DataLoader
    from ansible.plugins.loader import init_plugin_loader
    from ansible.vars.hostvars import HostVars
    from ansible.vars.manager import VariableManager

    context.CLIARGS = ImmutableDict(tags=[], skip_tags=[])
    # Ansible collects a group's hosts from its descendant groups through sets of
    # Group objects, so for a group with nested children the host order (and so
    # groups.<name>.0) depends on memory addresses. Hash groups by name, with the
    # fixed PYTHONHASHSEED render_scenario sets, to render the same output every run.
    Group.__hash__ = lambda self: hash(self.name)
    init_plugin_loader([ANSIBLE_COLLECTIONS_PATH])

    scenario_dir = SCENARIOS_DIR / name
    loader = DataLoader()
    loader.set_basedir(ansible_dir)
    with tempfile.TemporaryDirectory() as tmp:
        # group_vars next to the inventory, as in a real environment directory
        inventory_path = os.path.join(tmp, "inventory.ini")
        Path(inventory_path).write_text((scenario_dir / "inventory.ini").read_text())
        inventory = InventoryManager(loader=loader, sources=[inventory_path])
    variable_manager = VariableManager(loader=loader, inventory=inventory)
    variable_manager._hostvars = HostVars(inventory=inventory, variable_manager=variable_manager, loader=loader)
    # trusted as templates, as ansible-playbook loads playbooks and -e @file
    variable_manager._extra_vars = {
        **loader.load_from_file(str(scenario_dir / "extra_vars.yml"), trusted_as_template=True),
        **(extra_vars or {}),
    }
    for host in inventory.get_hosts():
        # gathered facts the role reads
        variable_manager.set_host_facts(host.name, {"memory_mb": {"real": {"total": 16000}}})
    return loader, inventory, variable_manager


def _render(name, ansible_dir):
    from ansible._internal._templating._template_vars import generate_ansible_template_vars
    from ansible.playbook.play import Play
    from ansible.template import Templar, trust_as_template

    loader, inventory, variable_manager = _setup(name, ansible_dir)

    rendered = {}
    for play_ds in loader.load_from_file(os.path.join(ansible_dir, "deploy_db.yml"), trusted_as_template=True):
        role_entries = [
            r for r in play_ds.get("roles", [])
            if (r if isinstance(r, str) else r.get("role")) == ROLE
        ]
        if not role_entries:
            continue
        play_key = (role_entries[0] if isinstance(role_entries[0], dict) else {}).get(
            "elasticsearch_cluster_group", "elasticsearch")
        play = Play.load(play_ds, variable_manager=variable_manager, loader=loader)
        hosts = inventory.get_hosts(play.hosts)
        for host in hosts:
            files = {}
            for block in play.compile():
                for task in _iter_tasks(block):
                    if task._role is None or task._role.get_name() != ROLE:
                        continue
                    if task.action not in TEMPLATING_ACTIONS | COPY_ACTIONS | CRON_ACTIONS:
                        continue
                    task_vars = variable_manager.get_vars(play=play, host=host, task=task)
                    templar = Templar(loader=loader, variables=task_vars)
                    for item_vars in _loop_items(task, templar, task_vars):
                        item_templar = templar.copy_with_new_env(available_variables=item_vars)
                        if not all(item_templar.evaluate_conditional(c) for c in task.when):
                            continue
                        files.update(_render_task(
                            task, item_templar, item_vars,
                            trust_as_template, generate_ansible_template_vars,
                        ))
            if files:
                rendered.setdefault(play_key, {})[host.name] = dict(sorted(files.items()))
    return rendered


def _render_tasks(name, ansible_dir, playbook, extra_vars):
    from ansible.errors import AnsibleUndefinedVariable
    from ansible.playbook import Playbook
    from ansible.template import Templar

    loader, inventory, variable_manager = _setup(name, ansible_dir, extra_vars)
    playbook = Playbook.load(os.path.join(ansible_dir, playbook), variable_manager=variable_manager, loader=loader)
    rendered = {}
    for play in playbook.get_plays():
        play_vars = variable_manager.get_vars(play=play)
        hosts = inventory.get_hosts(Templar(loader=loader, variables=play_vars).template(play.hosts))
        for host in hosts:
            for block in play.compile():
                for task in _iter_tasks(block):
                    if task.action in ("meta", "ansible.builtin.meta"):
                        continue
                    task_vars = variable_manager.get_vars(play=play, host=host, task=task)
                    templar = Templar(loader=loader, variables=task_vars)
                    try:
                        args = templar.template(task.args)
                    except AnsibleUndefinedVariable:
                        args = None  # needs loop items or registered results
                    rendered.setdefault(host.name, []).append({
                        "name": task.get_name(),
                        "action": task.action,
                        "args": args,
                        "loop": templar.template(task.loop) if task.loop else None,
                    })
    return rendered


def _iter_tasks(block):
    for task in block.block:
        if hasattr(task, "block"):
            yield from _iter_tasks(task)
        else:
            yield task


def _loop_items(task, templar, task_vars):
    if not task.loop:
        yield task_vars
        return
    for item in templar.template(task.loop):
        yield {**task_vars, "item": item}


def _render_task(task, templar, task_vars, trust_as_template, generate_ansible_template_vars):
    action = task.action
    role_path = Path(task._role._role_path)
    if action in TEMPLATING_ACTIONS:
        src = templar.template(task.args["src"])
        dest = templar.template(task.args["dest"])
        if dest.endswith("/"):
            dest += os.path.basename(src)
        fullpath = role_path / "templates" / src
        template_vars = {**task_vars, **generate_ansible_template_vars(
            path=src, fullpath=str(fullpath), dest_path=dest,
            include_ansible_managed="ansible_managed" not in task_vars,
        )}
        data_templar = templar.copy_with_new_env(available_variables=template_vars)
        content = data_templar.template(
            trust_as_template(fullpath.read_text()),
            escape_backslashes=False,
            overrides=dict(trim_blocks=True, lstrip_blocks=False, newline_sequence="\n"),
        )
        return {dest: content or ""}
    if action in COPY_ACTIONS and task.args.get("remote_src") and "src" in task.args:
        src = templar.template(task.args["src"])
        dest = templar.template(task.args["dest"])
        return {dest: f"(copy of {src} on the host)\n"}
    if action in COPY_ACTIONS and "src" in task.args:
        src = templar.template(task.args["src"])
        dest = templar.template(task.args["dest"])
        # the role's file is under version control, so name it rather than repeat it
        assert (role_path / "files" / src).is_file(), src
        return {dest: f"(copy of roles/{ROLE}/files/{src})\n"}
    if action in CRON_ACTIONS:
        args = {k: templar.template(v) for k, v in task.args.items()}
        if args.get("state", "present") == "absent":
            return {}
        schedule = " ".join(str(args.get(k, "*")) for k in ["minute", "hour", "day", "month", "weekday"])
        line = f"#Ansible: {args['name']}\n{schedule} {args['user']} {args['job']}\n"
        return {f"/etc/cron.d/{args['cron_file']}": line}
    return {}


def main(argv):
    if argv[0] == "--json":
        _, name, ansible_dir = argv
        json.dump(_render(name, ansible_dir), sys.stdout, indent=1)
    elif argv[0] == "--tasks":
        _, name, ansible_dir, playbook, extra_vars = argv
        json.dump(_render_tasks(name, ansible_dir, playbook, json.loads(extra_vars)), sys.stdout, indent=1)
    elif argv[0] == "--update":
        ansible_dir = argv[1] if len(argv) > 1 else REPO_ANSIBLE_DIR
        for name in scenario_names():
            print("updating", name)
            write_expected(name, render_scenario(name, ansible_dir))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
