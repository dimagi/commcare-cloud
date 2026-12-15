import difflib
import json
import os
import tempfile

from couchdb_cluster_admin.doc_models import ShardAllocationDoc
from couchdb_cluster_admin.utils import (
    get_db_list,
    get_shard_allocation,
    put_shard_allocation,
)

from commcare_cloud.commands import shared_args
from commcare_cloud.commands.ansible.helpers import run_action_with_check_mode
from commcare_cloud.commands.ansible.ops_tool import get_couch_config
from commcare_cloud.commands.command_base import Argument, CommandBase, CommandError
from commcare_cloud.environment.main import get_environment
from commcare_cloud.textui import puts

ALLOWED_ENVS = ('backup-production',)


class ResetCouchdbShardMap(CommandBase):
    command = 'reset-couchdb-shard-map'
    help = """
    Point every CouchDB database's shard map at the environment's only couch node.

    For a single node restored from a volume of a multi-node cluster, where
    the shard maps still name the old nodes (BCP "Prepare Couch Cluster").
    Only runs against backup-production, and refuses to run if the
    environment has more than one couchdb2 host.

    Before applying, shows a diff of each database's shard map (changelog
    collapsed to an entry count) and writes the full current.json and
    new.json (database name to shard map doc) for review; current.json
    doubles as a backup.
    """
    arguments = (
        shared_args.SKIP_CHECK_ARG,
        Argument('--output-dir', help="""
            Directory to write current.json and new.json to.
            Defaults to a new temporary directory.
        """),
    )

    def run(self, args, unknown_args):
        if args.env_name not in ALLOWED_ENVS:
            raise CommandError("{} only runs against {}, not {}.".format(
                self.command, ', '.join(ALLOWED_ENVS), args.env_name))
        environment = get_environment(args.env_name)
        couch_hosts = environment.groups['couchdb2']
        if len(couch_hosts) != 1:
            raise CommandError(
                "{} has {} couchdb2 hosts; this command only supports one.".format(
                    args.env_name, len(couch_hosts)))

        couch_config = get_couch_config(environment)
        node = 'couchdb@{}'.format(couch_hosts[0])
        changes = []
        for db_name in get_db_list(couch_config.get_control_node()):
            current_doc = get_shard_allocation(couch_config, db_name)
            changes.append((current_doc, single_node_allocation(current_doc, node)))

        def run_check():
            for current_doc, new_doc in changes:
                puts('{}: {} -> {}'.format(
                    current_doc.db_name,
                    ', '.join(sorted(current_doc.by_node)),
                    ', '.join(sorted(new_doc.by_node)),
                ))
                puts(shard_map_diff(current_doc, new_doc))
            output_dir = args.output_dir or tempfile.mkdtemp(prefix='couchdb-shard-map-')
            current_path, new_path = write_shard_maps(changes, output_dir)
            puts('\nWrote shard maps for review:')
            puts('  {}\n  {}'.format(current_path, new_path))
            puts('Compare them side by side with:')
            puts('  vi -O {} {}'.format(current_path, new_path))
            return 0

        def run_apply():
            for _, new_doc in changes:
                put_shard_allocation(couch_config, new_doc)
                puts('{}: updated'.format(new_doc.db_name))
            return 0

        return run_action_with_check_mode(run_check, run_apply, args.skip_check)


def single_node_allocation(doc, node):
    """Return a copy of ``doc`` with every shard range allocated to ``node``.

    The changelog is dropped, matching the manual "Prepare Couch Cluster"
    runbook step this replaces.
    """
    new_doc = ShardAllocationDoc(
        _id=doc._id,
        _rev=doc._rev,
        shard_suffix=doc.shard_suffix,
        props=doc.props,
    )
    new_doc.populate_from_range({shard: [node] for shard in doc.by_range})
    return new_doc


def shard_map_diff(current_doc, new_doc):
    """Unified diff of the stored shard map JSON against the one to be saved.

    Shows the whole doc rather than just the changed hunks, so every shard
    range can be seen under the new node. The changelog is shown as an
    entry count; it is long and only ever dropped, so its full diff would
    bury the by_node/by_range changes.
    """
    def lines(doc):
        doc_json = doc.to_json()
        doc_json['changelog'] = '<{} entries>'.format(len(doc.changelog))
        return json.dumps(doc_json, indent=2, sort_keys=True).splitlines()
    current_lines, new_lines = lines(current_doc), lines(new_doc)
    return '\n'.join(difflib.unified_diff(
        current_lines,
        new_lines,
        fromfile='{} (current)'.format(current_doc.db_name),
        tofile='{} (new)'.format(new_doc.db_name),
        # full context, so every shard range shows under the new node
        n=max(len(current_lines), len(new_lines)),
        lineterm='',
    ))


def write_shard_maps(changes, output_dir):
    """Write the current and new shard maps as JSON files in ``output_dir``.

    Each file maps database name to its shard map doc. Returns their paths.
    """
    os.makedirs(output_dir, exist_ok=True)
    paths = []
    for name, docs in [
        ('current.json', [current for current, _ in changes]),
        ('new.json', [new for _, new in changes]),
    ]:
        path = os.path.join(output_dir, name)
        with open(path, 'w') as f:
            json.dump({doc.db_name: doc.to_json() for doc in docs}, f, indent=2, sort_keys=True)
            f.write('\n')
        paths.append(path)
    return paths
