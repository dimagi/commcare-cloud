# Ansible Upgrade + Test Coverage — Jira Backlog

**Epic:** [SAAS-19886](https://dimagi.atlassian.net/browse/SAAS-19886)

## Context

commcare-cloud is pinned to **Ansible 4.10 (core 2.11)** on **controller Python
3.10** — years past EOL, blocking security fixes and modern syntax. Goal: reach
**ansible-core 2.22** on **Python 3.14**, with pinned collections instead of
the `ansible` package (decided in
[SAAS-20657](https://dimagi.atlassian.net/browse/SAAS-20657); see Notes →
Open questions).

Status (2026-12-16): `master` is on **ansible-core 2.22** on **Python 3.13**
([#7094](https://github.com/dimagi/commcare-cloud/pull/7094),
[#7090](https://github.com/dimagi/commcare-cloud/pull/7090)). Every ticket in
the epic is closed. #18 is optional and was not done; the role follow-ups
under [Remaining work](#remaining-work) are left for future work.

Scale: 53 roles, 63 playbooks, ~307 YAML files, plus custom modules/plugins,
with thin automated coverage today. CI (`.tests/tests.sh`) `--syntax-check`s
`deploy_stack.yml` (the ~18 playbooks it imports) and *executes* only the
`py3,commcarehq`-tagged subset of it against a `localhost`/`local`-connection
test env, then byte-compiles the rendered `localsettings.py`. So most roles are
parse-checked but never run, and standalone playbooks outside `deploy_stack.yml`
(`deploy_hq.yml`, `deploy_postgres.yml`, the `restart_*` / `deploy_citusdb` /
`deploy_proxy` set, etc.) get neither. That coverage gap is the upgrade's
biggest risk, so the test tickets come first.

Sequence: build a test safety net first, then step through versions, fixing
what each bump breaks. The interpreter moved in two hops: **3.10 → 3.12** (#28),
then **3.12 → 3.13** (#31) on core 2.21, before core 2.22 (#34), which needs
Python 3.13 or later.

### Highest-risk changes (v5–v14)

1. **Templating/conditional strictness**, peaking at core 2.19: string-boolean
   conditionals (v5), arithmetic outside `{{ }}` (v6), embedded-template
   conditionals (v8/CVE-2023-5764), and non-boolean `when:` as an error + native
   Jinja + inverted trust model (v12). → tickets 19–21.
2. **Collection removals** in every major version. Pin and explicitly install
   collections that were removed from Ansible. → #10–13. Resolved by
   depending on `ansible-core` with pinned collections (SAAS-20657): nothing
   is bundled, so a module from a collection we don't pin fails lint and
   syntax-check instead of disappearing silently.

---

## Backlog

"Depends" = ticket numbers. 1–5 are housekeeping; 6–9 build the test safety net;
10–25 are version-agnostic cleanup (10–16 dependency work; 17–25 deprecation
edits) and parallelize within their bands; 26–34 are mostly sequential version
bumps + rollout. Every cleanup ticket (10–25) must leave the tree green on 4.10
on its own. Order: #17 and #22 (certain to break), then the #26 bump branch;
fix each failure it surfaces on `master` before merging the bump.

### Housekeeping — independent, do first

#### 1. Drop `gitpython`
Used once in `ops_tool.py` (`git.Repo(search_parent_directories=True)`); replace
with a `subprocess` git call and remove from `pyproject.toml`/`uv.lock`.
Acceptance: repo root still resolves; dep gone; tests green.
Ticket: [SAAS-19887](https://dimagi.atlassian.net/browse/SAAS-19887)

#### 2. Remove stale Ubuntu 18.04 references
18.04 is unsupported. Search `18.04|bionic`.
Delete `ansible_distribution_version == '18.04'` branches.
Acceptance: none remain; 22.04 path unaffected.
Ticket: [SAAS-19888](https://dimagi.atlassian.net/browse/SAAS-19888)

#### 3. Remove the CitusDB automation
CitusDB is no longer used; remove its install/management automation.
- Delete `deploy_citusdb.yml` and the `roles/citusdb/` role.
- Remove the citus import/host blocks from `deploy_db.yml` and the `!citusdb`
  exclusions in `deploy_postgres.yml` / `wipe_postgres.yml` /
  `setup_pg_standby.yml` and the `pg_upgrade_*` playbooks.
- Untangle the PostgreSQL coupling (the non-trivial part): the
  `citusdb_master` / `citusdb_worker` routing in
  `environment/schemas/postgresql.py`, the citus worker ACL block in
  `roles/postgresql_base/templates/pg_hba.conf.j2`, the
  `allow_direct_citusdb_access` default, and the citus pgbouncer vars
  (`roles/citusdb/vars/pgbouncer_workers.yml` + `roles/pgbouncer` routing).
- Drop `group_vars/citusdb_master.yml` / `citusdb_worker.yml`, the `Citusdb`
  service class in `commands/ansible/service.py`, the citus monitoring entries
  (`roles/datadog/defaults/main.yml`, `monitors/pg_replication_delay.yml`), and
  the citus host in `environments/development/postgresql.yml`.
- The `citusdb` / `citusdb_master` / `citusdb_worker` inventory groups become
  unused — drop them from example environments where present.
- Remove CitusDB docs (`docs/source/services/postgresql/upgrade_citusdb.rst`;
  trim citus from `postgresql.rst`) and publish a changelog entry.
Acceptance: no `citus` references remain; `deploy-stack` unaffected.
Ticket: [SAAS-19889](https://dimagi.atlassian.net/browse/SAAS-19889)

#### 4. Remove the RabbitMQ automation
The Celery broker has migrated to Redis (changelog `0096`; RabbitMQ support
ended 2026-06-01), so RabbitMQ is no longer used — remove its automation.
- Delete `deploy_rabbitmq.yml` and the `roles/rabbitmq/` role.
- Remove the rabbitmq import/host blocks from `deploy_db.yml` and the rabbitmq
  plays in `ping.yml`, `stop_servers.yml`, `status_check.yml`, and
  `deploy_cloudwatch_logs.yml`.
- Drop `group_vars/rabbitmq.yml`, the `RabbitMq` service class in
  `commands/ansible/service.py`, the `rabbit` forward-port in
  `inventory_lookup.py`, the rabbitmq datadog integration
  (`roles/datadog/defaults/main.yml` + `templates/rabbitmq.yaml.j2`), the Celery
  Flower AMQP wiring (`supervisor_celery_flower.conf.j2`), and the rabbitmq
  alias in `roles/common/templates/etc_aliases.j2`.
- The `rabbitmq` inventory group becomes unused — drop the `[rabbitmq:children]`
  blocks from the example/inventory templates and the `AMQP_*` / `OLD_AMQP_*`
  env wiring from example environments.
- Graham: something failed on removing the `[rabbitmq]` group from inventory.ini
  Since then, he's done it again and can't reproduce the issue.
- Remove RabbitMQ docs (`docs/source/services/rabbitmq/*`) and the
  commcare-ports / firefighting references; publish a changelog entry  with
  action: remove `[rabbitmq]` from inventory.
Acceptance: no rabbitmq/AMQP install references remain; `deploy-stack` and
Celery (on the Redis broker) are unaffected; `test_getinventory.py` is updated.
Ticket: [SAAS-19890](https://dimagi.atlassian.net/browse/SAAS-19890)

#### 5. Remove the Prometheus install automation
Remove `deploy_prometheus.yml` and all dependencies used only by it from
`requirements.yml`.
- Check references to `prometheus` / `grafana` / `alertmanager` /
  `node_exporter` / `bdellegrazie.postgres_exporter` / `gantsign.golang`.
- Check relevance of `group_vars/prometheus.yml`, `group_vars/alertmanager.yml`,
  `environment/schemas/prometheus.py` + its wiring in `environment/main.py`.
- The `prometheus`/`alertmanager`/`grafana`/`prometheus_proxy` inventory groups
  become unused — drop them from example environments where present.
- Remove Prometheus installation docs.
- Keep app-level, gated by `prometheus_monitoring_enabled`, independent of the
  server install: the `localsettings.py.j2` metrics-provider injection;
  `supervisor_prometheus.conf.j2` + `django_bash_runner.sh.j2`; the
  `PROMETHEUS_MULTIPROC_DIR` / `PROMETHEUS_PUSHGATEWAY_HOST` env wiring in the
  `commcarehq` role tasks (webworkers/pillowtop/management_commands/celery); the
  gated "Prometheus Supervisor Config" / "Prometheus Django runner" plays in
  `deploy_commcarehq.yml`; and `prometheus_monitoring_enabled` / `metrics_home`
  in `group_vars/all.yml`. HQ still exposes `/metrics`; Prometheus scrapes it.
- Publish a change log entry: while Prometheus is still supported for
  monitoring, commcare-cloud will no longer install the Prometheus monitoring
  stack. Operators who want Prometheus/Grafana can stand it up themselves
  following Prometheus' own docs.
Prior art — both **close here**, superseded by removal:
[#6520](https://github.com/dimagi/commcare-cloud/pull/6520) /
[#6524](https://github.com/dimagi/commcare-cloud/pull/6524) — the cloudalchemy
upgrade attempts.
Acceptance: `deploy_prometheus.yml` et al are gone; `test_install.py` and the
monitoring docs are updated; `deploy-stack` is unaffected; and with
`prometheus_monitoring_enabled` still settable + set to `True`, the
`deploy_commcarehq` path renders localsettings + supervisor configs
(syntax/Molecule green with the flag both on and off).
Decision thread:
https://dimagi.slack.com/archives/CNQ636095/p1781277055592099?thread_ts=1781210489.586889&cid=CNQ636095
Ticket: [SAAS-19891](https://dimagi.atlassian.net/browse/SAAS-19891)

### Safety net — build verification before touching versions

#### 6. CI lint + syntax for all playbooks
Add `ansible-lint` (dev dep) and extend `--syntax-check` to cover the
top-level playbooks *not* reached by the existing `deploy_stack.yml` check —
`deploy_hq.yml`, `deploy_postgres.yml`, the `restart_*` / `deploy_proxy` set,
etc. (`deploy_stack.yml` and its ~18 imports are already syntax-checked by
`.tests/tests.sh`; `deploy_prometheus.yml` is excluded — it's being removed in
#5); capture existing violations as a baseline. Full FQCN module normalization
is low-priority baseline debt (short names resolve fine; collection moves are
handled by #10–11).
Acceptance: new non-blocking `lint.yml` fails on new violations; green on day one.
Ticket: [SAAS-19958](https://dimagi.atlassian.net/browse/SAAS-19958)
Follow-up: [SAAS-19980](https://dimagi.atlassian.net/browse/SAAS-19980) (reduce the ansible-lint ignore list)

#### 7. Refresh Vagrant harness to 22.04
`Vagrantfile` is `ubuntu/bionic64` (18.04); upgrade it, verify provisioning,
document the local full-stack flow.
Acceptance: `vagrant up` + `deploy-stack` completes on 22.04 on current Ansible.
Ticket: [SAAS-19959](https://dimagi.atlassian.net/browse/SAAS-19959)
Follow-up: [SAAS-20034](https://dimagi.atlassian.net/browse/SAAS-20034) (full `deploy-stack` on the Vagrant harness)

#### 8. Molecule scaffolding + one reference role
Add Molecule (docker driver) with a shared base config and a worked example for
one simple role (e.g. `swap` or `logrotate`, which already has a `tests/` stub).
Wire a Molecule job into CI. Document "how to add a Molecule scenario." Keep
test code separate from production code.
Acceptance: `molecule test` converge + idempotence green locally and in CI on 22.04.
Ticket: [SAAS-19960](https://dimagi.atlassian.net/browse/SAAS-19960)

#### 9. Molecule coverage for critical roles
Add Molecule converge/idempotence scenarios for the operationally critical,
untested roles: postgresql(_base), pgbouncer, couchdb2, kafka, redis,
elasticsearch, nginx, proxy/haproxy. Likely one Jira ticket per role/group.
Acceptance: each converges twice with no changes; basic service-up asserts.
Depends: 8.
Outcome: SAAS-19961 became a prioritization pass. Vagrant `deploy-stack` already
runs the roles listed above, so Molecule went to the roles it doesn't run (the
role tickets below). [Appendix C](#appendix-c-module-coverage-and-test-priority)
has the coverage report and the remaining priorities.
Ticket: [SAAS-19961](https://dimagi.atlassian.net/browse/SAAS-19961)
Scoping: [SAAS-20358](https://dimagi.atlassian.net/browse/SAAS-20358)
Role tickets:
- datadog: [SAAS-20255](https://dimagi.atlassian.net/browse/SAAS-20255)
- http_proxy: [SAAS-20256](https://dimagi.atlassian.net/browse/SAAS-20256)
- chaos: [SAAS-20257](https://dimagi.atlassian.net/browse/SAAS-20257)
- cloudwatch_logs: [SAAS-20258](https://dimagi.atlassian.net/browse/SAAS-20258)
- backups: [SAAS-20259](https://dimagi.atlassian.net/browse/SAAS-20259)
- ecryptfs: [SAAS-20261](https://dimagi.atlassian.net/browse/SAAS-20261)
- commcare-audit: [SAAS-20359](https://dimagi.atlassian.net/browse/SAAS-20359)
- kinesis_agent: [SAAS-20360](https://dimagi.atlassian.net/browse/SAAS-20360)
- pg_repack: [SAAS-20361](https://dimagi.atlassian.net/browse/SAAS-20361)
  (Won't Fix, see Appendix C)
- deploy_hq release setup:
  [SAAS-20362](https://dimagi.atlassian.net/browse/SAAS-20362) (Won't Fix,
  covered by [#7001](https://github.com/dimagi/commcare-cloud/pull/7001))
- deploy_hq static files and translations:
  [SAAS-20363](https://dimagi.atlassian.net/browse/SAAS-20363)
- deploy_hq migrations and commission_hosts:
  [SAAS-20364](https://dimagi.atlassian.net/browse/SAAS-20364) (Won't Fix,
  migrations covered by #7001; commission_hosts is left to staging deploys)
- sentry: [SAAS-20365](https://dimagi.atlassian.net/browse/SAAS-20365)
  (Won't Fix, see Appendix C)

### Dependency work — collections + roles, version-agnostic, run on 4.10

Outcome: [SAAS-20657](https://dimagi.atlassian.net/browse/SAAS-20657)
([#7080](https://github.com/dimagi/commcare-cloud/pull/7080)) replaced the
`ansible` package with `ansible-core~=2.17.14` and pins every collection we use
in `src/commcare_cloud/ansible/galaxy/requirements.yml`, at the versions
Ansible 10.7 bundles. `uv sync` installs them, and `manage-commcare-cloud
install` is now a no-op. With the FQCN work in
[SAAS-20655](https://dimagi.atlassian.net/browse/SAAS-20655)
([#7049](https://github.com/dimagi/commcare-cloud/pull/7049),
[#7050](https://github.com/dimagi/commcare-cloud/pull/7050)), that covers #10,
#11 and #13. The text below is the original plan.

Ansible 4 bundles `community.postgresql` and `ansible.posix`, so their short
module names resolve today; #10–11 declare them. Pin each new collection at the
newest version whose `requires_ansible` admits core 2.11.
`src/commcare_cloud/manage_commcare_cloud/tests/test_install.py` hard-codes the
`requirements.yml` entries, so every ticket here that edits `requirements.yml`
updates it too.

#### 10. Adopt `community.postgresql` (declare + migrate `postgresql_*`)
Add `community.postgresql` to `requirements.yml`, then FQCN-ify
`postgresql_user/db/privs/set/query/ext/lang` and drop `encrypted:` (still
accepted by community.postgresql 3.9.0 in Ansible 10; `set_up_dbs.yml:51` and
`:192`).
Files (30 uses):
- roles: `postgresql_base` (`set_up_dbs.yml`), `postgresql` (`main.yml`,
  `plproxy.yml`), `pg_repack`, `sentry`
- playbooks: `setup_pg_logical_replication.yml` (12 `postgresql_query`, 2
  `postgresql_ext`), `wipe_postgres.yml`
`pg_replication_slot` is a custom module in `library/`, not a
community.postgresql module. It is the only postgres module in
`postgresql_base/tasks/main.yml`, `pg_upgrade_finalize.yml` and
`promote_pg_standby.yml`. Replacing it with
`community.postgresql.postgresql_slot` is optional and out of scope.
Acceptance: `ansible-galaxy install -r` resolves the collection; syntax clean;
Vagrant `deploy-stack` green with the development environment covering
project_db, repeaters and plproxy, plus the `set_up_dbs.yml` remote-DB Molecule
scenario (Appendix C, item 2).
Depends: Appendix C item 2
([SAAS-20370](https://dimagi.atlassian.net/browse/SAAS-20370),
[SAAS-20371](https://dimagi.atlassian.net/browse/SAAS-20371)), both done.
Ticket: [SAAS-20606](https://dimagi.atlassian.net/browse/SAAS-20606), done by
SAAS-20655 and SAAS-20657. The `encrypted:` item moved
to #29–30: the option belongs to the collection, and 3.9.0 still accepts it.

#### 11. Adopt `ansible.posix`
Add `ansible.posix` to `requirements.yml`, then FQCN-ify its modules:
- `synchronize`: `roles/deploy_hq/tasks/staticfiles_*`
- `authorized_key`: `roles/setup_auth_keys.yml`, bootstrap-users (`main.yml`,
  `remove_users.yml`)
- `mount`: common, shared_dir, ecryptfs, lvm
- `sysctl`: swap, redis, postgresql, pgbouncer, elasticsearch,
  `deploy_logstash.yml`
Acceptance: collection installs; refs resolve to `ansible.posix.*`; lint clean;
deploy_hq static files Molecule scenario
([SAAS-20363](https://dimagi.atlassian.net/browse/SAAS-20363)) and Vagrant
`deploy-stack` green.
Ticket: [SAAS-20607](https://dimagi.atlassian.net/browse/SAAS-20607), done by
SAAS-20655 and SAAS-20657.

#### 12. Audit `community.general` + `dimagi.commcare_logstash`
Decide whether `community.general 7.4.0` is still required and at what version,
and confirm `dimagi.commcare_logstash` loads on the target cores. (The other
Dimagi collection, `dimagi.commcare_prometheus`, is removed in #5, so it drops
out of this audit.) Record each collection's `requires_ansible` and confirm it
admits core 2.21 (v14 excludes incompatible collections by default).
community.general modules in use: ufw, snap, django_manage, pam_limits,
timezone, monit, yarn, filesystem, lvg/lvol, supervisorctl, alternatives,
apache2_module, npm, git_config, and the `dig` lookup.
`dimagi.commcare_logstash` is used only by `deploy_logstash.yml`.
Also fix `roles/formplayer/meta/main.yml`: its `collections:` entry lists the
module `community.general.monit` instead of a collection.
Acceptance: necessity decision recorded; a compat-matrix entry per surviving
collection.
Ticket: [SAAS-20608](https://dimagi.atlassian.net/browse/SAAS-20608) (Won't Fix, folded into #26; meta fix in #17)
Outcome: `dimagi.commcare_logstash` was vendored into the `logstash` role
([#7032](https://github.com/dimagi/commcare-cloud/pull/7032)), and #26 drops the
`community.general` pin, which leaves `requirements.yml` with no collections.
SAAS-20657 pins it again (9.5.2), along with the other collections.

#### 13. Removed-collection audit (collections dropped v5–v14)
The repo uses short module names (FQCN is ~6 tasks total), so grep the *short
module names* of every collection removed from the `ansible` package across
v5–v14 (per each version's changelog). Pin and explicitly install any still in
use.
Known case: the `ipaddr` filter (es_rolling_restart, common, couchdb2,
elasticsearch and `pg_hba.conf.j2` templates). It moved from
`ansible.netcommon` to `ansible.utils.ipaddr`, needs `netaddr`, and nothing
declares it.
Acceptance: nothing in-use silently disappears at any version step; pins added.
Ticket: [SAAS-20609](https://dimagi.atlassian.net/browse/SAAS-20609)
Status: `ipaddr` resolves as `ansible.utils.ipaddr`, and `netaddr` is declared.
With ansible-core, an unpinned collection's module fails lint and
syntax-check. A scan of filters, tests and lookups, which resolve only at run
time, found one leftover: `lookup('dig', ...)` by its short name (7 uses),
which core redirects to `community.general.dig`. Done: no short-name `dig`
lookups remain on `master`.

#### 14. Standalone-role maintenance audit; drop orphaned roles
Use the Appendix B matrix as the baseline: for each *role* in `requirements.yml`
record archived flag, last activity, target-core compatibility. The monitoring
roles (`cloudalchemy.*`, plus the transitive `gantsign.golang` /
`bdellegrazie.postgres_exporter`) are removed wholesale in #5, so this ticket
covers the survivors: `DavidWittman.redis`, `sansible.logstash`, the
`andrewrothstein.*` couchdb roles.
Acceptance: role compat matrix complete; orphaned pins removed or justified.
Ticket: [SAAS-20610](https://dimagi.atlassian.net/browse/SAAS-20610) (Won't Fix, folded into #27)
Outcome: `sansible.logstash` and its transitive `sansible.java` /
`sansible.users_and_groups` are vendored
([#7027](https://github.com/dimagi/commcare-cloud/pull/7027),
[#7026](https://github.com/dimagi/commcare-cloud/pull/7026),
[#7032](https://github.com/dimagi/commcare-cloud/pull/7032)). The
`andrewrothstein.*` couchdb roles are inlined as `couchdb2-config` in
[#7046](https://github.com/dimagi/commcare-cloud/pull/7046).

#### 15. Vendor or replace `tmpreaper`
Abandoned but trivial (`ANXS/tmpreaper`, dead since 2017); used by
`deploy_tmpreaper.yml` and `deploy_commcarehq.yml`. Risk is removed syntax (`with_items`, bare `warn:`, string-bool
`when:`) failing on the target core. Fork into the repo as a local role under
`roles/` (preferred — a maintainable copy we can fix forward) or replace with a
few inline tasks; re-point `requirements.yml` / refs.
Acceptance: resolves to a repo-local role (or inline tasks); no abandoned pin
remains; Vagrant `deploy-stack` green (`deploy_tmpreaper.yml` is part of it).
Ticket: [SAAS-20611](https://dimagi.atlassian.net/browse/SAAS-20611) (Won't Fix unless a bump breaks it)

#### 16. Vendor or replace `ansible-logrotate`
Same approach as #15 (`nickhammond`, dead since 2018). Heavily used:
`common/tasks/logging.yml` includes it, so nearly every host runs it; test
broadly. Also used by bootstrap-users, devops_scripts, the couchdb2 proxy
partials, and `deploy_couchdb2.yml` / `deploy_proxy.yml` /
`deploy_webworker.yml`. `common`'s `meta` dependency is on the local
`roles/logrotate`, a different role; a vendored copy must not clash with that
name.
Acceptance: resolves to a repo-local role (or inline tasks); no abandoned pin
remains; Vagrant `deploy-stack` green (`common` has no Molecule scenario).
Ticket: [SAAS-20612](https://dimagi.atlassian.net/browse/SAAS-20612) (Won't Fix unless a bump breaks it)

### Deprecation cleanup — version-agnostic, run on 4.10

#### 17. Remove `warn:` on command/shell
13, all in `ping.yml`; removed in core 2.14. Also fix the `collections:`
entry in `roles/formplayer/meta/main.yml` (from #12).
Acceptance: none remain; lint clean.
Ticket: [SAAS-20613](https://dimagi.atlassian.net/browse/SAAS-20613), done
([#7023](https://github.com/dimagi/commcare-cloud/pull/7023))

#### 18. Convert `with_*` to `loop:`
Largest change: ~125 across ~21 files. Add appropriate filters/`lookup`.
Mechanical; split on playbook and role.
Prior art: [#6209](https://github.com/dimagi/commcare-cloud/pull/6209) /
[#6235](https://github.com/dimagi/commcare-cloud/pull/6235) carry the same kind
of mechanical loop/`include_tasks` rewrite; they close in #19.
Acceptance: no `with_*` keys remain; for each touched role, its Molecule
scenario is green if it has one, otherwise Vagrant `deploy-stack` is green
(Appendix C).
Depends: interleave with 10–11, 17.
Status: not done, no ticket. 110 `with_*` keys remain in 41 files (72 of them
`with_items`). core 2.22 still accepts `with_*`, so this didn't block any bump;
it's optional cleanup.

#### 19. Normalize shorthand, boolean, and string-boolean conditionals
- Convert `action:`/`debug: msg=` to mapping form
- `no/yes` → `false/true`.
- **v5:** `when:` no longer coerces `"true"/"false"` strings (any non-empty
  string is truthy) — inspect `when:`/`failed_when:`/`changed_when:` on string
  vars and add `| bool`. Silent change: found by inspection, not lint.
Prior art: [#6209](https://github.com/dimagi/commcare-cloud/pull/6209) /
[#6235](https://github.com/dimagi/commcare-cloud/pull/6235) ("changes for
ansible upgrade 9.1.0/9.2.0") are the `include:` → `include_tasks:` +
module-shorthand rewrites — **close both here**. Their `include_tasks` portion
also satisfies the mechanical work noted in #18.
Acceptance: lint clean; no `when:` relies on implicit string→bool.
Status: done in [SAAS-20677](https://dimagi.atlassian.net/browse/SAAS-20677)
(#7088), no ticket of its own. The `| bool` and explicit-test fixes came with
core 2.19 failing non-boolean conditionals. The `action:` and `yes` matches
left on `master` are in templates and a README, not tasks.

#### 20. Move arithmetic/concatenation inside Jinja (Ansible 6/core 2.13)
Arithmetic and concatenation are no longer allowed *outside* a Jinja template.
`'[1] + {{ [2] }}'` → `'{{ [1] + [2] }}'`. Grep `}}` adjacent to operators.
Acceptance: lint clean. Hard to fully detect on 4.10, so re-verify at 4→10.
Depends: 9.
Status: no ticket and no separate pass. The bumps to core 2.17, 2.21 and 2.22
merged with CI green, so nothing that lint, syntax-check or Molecule runs
still has this problem.

#### 21. Harden conditional templating — highest-risk (the v8 + v12 arc)
- **v8/CVE-2023-5764** (core 2.15): embedded-template conditionals fail "unsafe"
  — reference untrusted values as plain Jinja vars, not embedded templates.
- **v12** (core 2.19): non-boolean `when:` is now an error — make conditionals
  explicitly boolean.
- **v12 native Jinja + trust model:** non-strings don't auto-stringify, only
  trusted strings render, and `omit` in loops drops immediately — flag dependents.
Build the candidate list from a repo-wide grep of `when:` / `failed_when:` /
`changed_when:` / `assert`.
Acceptance: triaged on 4.10; full verification only on core 2.15 & 2.19 (see #29).
Depends: 9.
Status: done in [SAAS-20677](https://dimagi.atlassian.net/browse/SAAS-20677)
(#7088), no ticket of its own.

#### 22. Fix ansible.cfg Galaxy URL
`old-galaxy.ansible.com` → `galaxy.ansible.com`.
Acceptance: galaxy installs resolve.
Ticket: [SAAS-20614](https://dimagi.atlassian.net/browse/SAAS-20614) (Won't
Fix, done in #26)

#### 23. Update custom plugins/modules for the newer core API
`module_utils._text` → `module_utils.common.text.converters`; `logging.warn` →
`warning`. Re-verify `cchq_aws_secret.py` and `library/*` against the target
`AnsibleModule`. Files: `plugins/inventory/csv.py`,
`plugins/lookup/cchq_aws_secret.py`, `library/*`.
Acceptance: import/run on target core; `test_csv_inventory.py` passes.
Progress: #26 switches `cchq_aws_secret.py` from `aws_secret` to
`secretsmanager_secret` and sets `#!/usr/bin/python` on the `library/`
modules. The `module_utils._text` import in `csv.py` and the two
`logging.warn` calls in `cchq_aws_secret.py` were fixed in
[SAAS-20656](https://dimagi.atlassian.net/browse/SAAS-20656). Done.

#### 24. Audit in-code `ansible.*` imports + version gate
Review CLI imports (`InventoryManager`, `DataLoader`, `VariableManager`,
vault/dumper helpers) for API drift; raise `min_ansible_version` (currently
`2.10.0`) on each step.
Acceptance: CLI imports succeed per target core; gate matches shipped version.
Status: done, no ticket of its own. `min_ansible_version` went up with each
bump and is `2.22.0` after
[SAAS-20679](https://dimagi.atlassian.net/browse/SAAS-20679).

#### 25. Audit Ansible 13/core-2.20 behavior changes
Prefer `ansible_facts.*` over bare `ansible_*` facts (`INJECT_FACTS_AS_VARS`
flips to `False` in 2.24); the `failed_when` suppressed-error key is now
`failed_when_suppressed_exception`. `include_vars`: `extensions`/`ignore_files`
must be lists, not strings.
Acceptance: CLI imports succeed on each target core; verified at 12→14 (#30).
Status: done in [SAAS-20677](https://dimagi.atlassian.net/browse/SAAS-20677)
(#7088), no ticket of its own: tasks use `ansible_facts`. The
`DavidWittman.redis` role still uses top-level facts; see
[Remaining work](#remaining-work).

### Version bumps — sequential, after a full test pass

#### 26. Ansible 4 → 10 (core 2.11→2.17)
The core/package upgrade. Ansible 10 is the highest reachable on Python 3.10.
Raise the `ansible` pin and `min_ansible_version`; re-pin collections to
core-2.17-compatible versions. Drop the `community.general` 7.4.0 pin; Ansible
10.7.0 bundles 9.5.2 (#12).
Run the full suite on the bump branch; land each fix it surfaces on `master`
first.
This is also the first core (2.12+) that supports ansible-lint 6.2+: bump
ansible-lint here, drop the `ansible_lint.py` ignore-file backport (now native),
and regenerate the baseline — rule IDs gain sub-tags (`var-naming[pattern]`) and
new rules (`fqcn`, `name[casing]`) surface. Revisit the two `.ansible-lint-ignore`
survivors: `var-naming` can move to per-var inline `# noqa` (6.x reports the real
vars-file line; 5.4.0 defaults to line 1 and can't be noqa'd), and `load-failure`
either resolves via 6.x's cross-role import handling or stays (no loadable line to
annotate).
Prior art: Dependabot [#6895](https://github.com/dimagi/commcare-cloud/pull/6895)
(ansible 4→10.7.0) and [#6444](https://github.com/dimagi/commcare-cloud/pull/6444)
(ansible-core 2.11→2.17.7) — **close both here** (they only touch the pin, so
can't merge until the bump branch is green).
Acceptance: core 2.17 installs; `deploy_hq.yml` syntax-check green; full suite
(see Notes → Verification layers) green on Ansible 10.
Fallback: bisect via 6/8 if failures are hard to localize.
Depends: 17, 22, and fixes the bump branch surfaces.
Ticket: [SAAS-20615](https://dimagi.atlassian.net/browse/SAAS-20615)
Status: done ([#7047](https://github.com/dimagi/commcare-cloud/pull/7047)).
Fixes landed on `master` first:
[#7027](https://github.com/dimagi/commcare-cloud/pull/7027) and
[#7026](https://github.com/dimagi/commcare-cloud/pull/7026) (vendor the
`sansible` roles that used bare `include:`, removed in core 2.16),
[#7032](https://github.com/dimagi/commcare-cloud/pull/7032) (vendor and merge
the logstash roles), and
[#7040](https://github.com/dimagi/commcare-cloud/pull/7040) (clean
`deploy-stack` check mode on staging; sorted ES seed hosts).
Follow-up: violations of the new ansible-lint 26 rules are recorded in
`.ansible-lint-ignore`. [SAAS-20655](https://dimagi.atlassian.net/browse/SAAS-20655)
fixes them, along with the playbooks lint can't load, before the ansible-core
investigation (SAAS-20657).

#### 27. Re-pin surviving standalone roles + re-test
Bump the still-maintained roles to their newest releases and re-test on core
2.17: `DavidWittman.redis`, `sansible.logstash`, the `andrewrothstein.*` SHAs
(couchdb, couchdb-cluster). Done here because verification needs the new core.
Includes #14's audit.
Acceptance: Vagrant `deploy-stack` green on Ansible 10, which runs the redis
and couchdb roles; pins updated. Development has no `logproxy` group, so
nothing runs `sansible.logstash`: test it on staging, or add a `logproxy` host
to development first.
Depends: 26.
Status: done as part of
[SAAS-20615](https://dimagi.atlassian.net/browse/SAAS-20615).
`sansible.logstash` is vendored (#7032), the `andrewrothstein.*` roles are
removed in
[#7046](https://github.com/dimagi/commcare-cloud/pull/7046), and
`DavidWittman.redis` 1.2.12 is already its newest release. The #26 test runs
covered redis, tmpreaper and ansible-logrotate on Ansible 10.

#### 28. Controller Python 3.10 → 3.12
3.12 is the latest Python explicitly supported by Ansible 10–12. Raise
`requires-python`, `.python-version`, CI matrix, base images; refresh `uv.lock`.
Optional: install + run tests on 3.14; if no blockers, jump to 3.14 here.
Acceptance: full suite green on Python 3.14 or 3.12 / Ansible 10.
Depends: 26 (with 27 green).
Ticket: [SAAS-20656](https://dimagi.atlassian.net/browse/SAAS-20656). It also
does the rest of #23. Ansible 10 supports controller Python only up to 3.12,
so the 3.14 option above doesn't apply. Done.

#### 29. Ansible 10 → 12 (core 2.17→2.19)
With ansible-core (SAAS-20657), #29 and #30 are one ticket: core 2.17 → 2.21,
with the collections updated to the versions the latest Ansible 14 release
bundles (see the comment in `galaxy/requirements.yml`). Land 2.19 as its own
PR if the templating breakage is large.
Ticket: [SAAS-20677](https://dimagi.atlassian.net/browse/SAAS-20677) (with #30),
done ([#7088](https://github.com/dimagi/commcare-cloud/pull/7088))

Isolates the v12 templating overhaul, where #21 gets exercised and most breakage
is expected. Re-pin collections.
Prior art: Dependabot [#6758](https://github.com/dimagi/commcare-cloud/pull/6758)
**close it here**.
Acceptance: full suite green on 12 with zero templating/conditional errors.
Depends: 28, 21.

#### 30. Ansible 12 → 14 (core 2.19→2.21)
Confirm #25 changes and the per-collection `requires_ansible` gate (#12); final
collection re-pin. Runs on the #28 interpreter (3.12, or 3.14 if the #28
optional was taken).
Acceptance: full suite green on 14.
Depends: 29, 25.
Ticket: [SAAS-20677](https://dimagi.atlassian.net/browse/SAAS-20677) (with #29),
done ([#7088](https://github.com/dimagi/commcare-cloud/pull/7088))

#### 31. Controller Python 3.12 → 3.14
Runs on core 2.21, before #34. Core 2.20+ are the first to officially support
Python 3.14. Raise `requires-python`, `.python-version`, CI matrix, base images;
refresh `uv.lock`. Verify own deps publish 3.14 wheels (esp. `cryptography`);
fall back to 3.13 if necessary. Check how control machines get the new
interpreter, and whether `init.sh` or uv handles it without manual steps.
Acceptance: full suite green.
Depends: 30.
Ticket: [SAAS-20678](https://dimagi.atlassian.net/browse/SAAS-20678), done on
Python 3.13 instead of 3.14
([#7090](https://github.com/dimagi/commcare-cloud/pull/7090)).

#### 34. ansible-core 2.21 → 2.22
Core 2.22 needs Python 3.13+ on the controller and is supported until about
May 2028. Update the collections to the versions the latest Ansible 15
release bundles.
Main risk: secret masking. 2.22 replaces every registered secret value with
`$REDACTED$` in all output, including inside other words, with no minimum
length. The `ansible_vault` backend registers every vault value, including
usernames and short numeric IDs, so a short value could mask part of a path
or of the deployed SHA that `deploy/commcare.py` reads through `ansible_json`.
This affects Vagrant and third-party environments; `aws-secrets` values aren't
registered.
Acceptance: full suite green; Vagrant `deploy-stack` and `cchq development
deploy` with a dev vault that includes short values; the deploy records an
unmasked SHA.
Depends: 31.
Ticket: [SAAS-20679](https://dimagi.atlassian.net/browse/SAAS-20679), done
([#7094](https://github.com/dimagi/commcare-cloud/pull/7094)). A launcher
skips non-secret vault values when registering them for masking, and
`aws-secrets` values are now masked too.

### Validation & rollout

#### 32. Full-stack sign-off
End-to-end `deploy-stack` on Vagrant and the `tests/cloud/` Docker harness
against the final stack; idempotence pass.
Acceptance: clean monolith install + re-converge with zero unexpected changes.
Depends: 34, 8.
Status: done as acceptance for
[SAAS-20679](https://dimagi.atlassian.net/browse/SAAS-20679).

#### 33. Docs
New minimum Python, upgrade outcome, Molecule/Vagrant workflows, changelog.
Acceptance: a new contributor can run the ansible test suite from docs alone.
Depends: 32.
Status: done, no ticket. Docs were updated with each change. No changelog
entry is needed for the new Python: `uv sync` installs it.

### Remaining work

Follow-ups found during the bumps, left for future work:

- **`DavidWittman.redis` top-level facts.** The role (1.2.12, its newest
  release) reads `ansible_os_family`, `ansible_service_mgr` and
  `ansible_processor_cores`, which stop working when `INJECT_FACTS_AS_VARS`
  defaults to `False` in core 2.24. Upgrade, fork or replace it before then.
- **Sentry role.** `roles/sentry/tasks/clickhouse.yml` is the last use of
  `apt_key` / `apt_repository`, which core 2.25 removes. The role looks
  unused (no environment has a `sentry` group, and its ClickHouse repo
  returns 404), so remove it rather than convert it.
- **`tmpreaper` and `ansible-logrotate`** (#15, #16) are still pinned to
  abandoned Galaxy roles. They passed every bump, so they were left alone.

---

## Glossary

- **Converge** (Ansible/Molecule): apply a role/playbook to a target host. A run
  *converges* when it completes with no errors. Paired with **idempotence** — a
  second run reports **zero changes** — this is the standard pass condition for
  Molecule scenarios (#8, #9) and full-stack re-runs (#32).
- **Scrape** (Prometheus): Prometheus' pull model — it periodically fetches the
  `/metrics` HTTP endpoint a target exposes. After #5, HQ still exposes its
  metrics endpoint (the kept app-level integration), but the Prometheus server
  that scrapes it is operator-managed, not installed by commcare-cloud.

---

## Appendix A: Ansible/Python version matrix

Version → core → control-node Python (for sequencing):

| Ansible | core | Control Python | Status |
|--|--|--|--|
| 4  | 2.11 | 3.10 | Unmaintained (EOL) |
| 5  | 2.12 | 3.10-? | Unmaintained (EOL) |
| 6  | 2.13 | 3.10-? | Unmaintained (EOL) |
| 7  | 2.14 | 3.10-? | Unmaintained (EOL) |
| 8  | 2.15 | 3.10-? | Unmaintained (EOL) |
| 9  | 2.16 | 3.10-? | Unmaintained (EOL) |
| 10 | 2.17 | 3.10–3.12 | Unmaintained (EOL) |
| 11 | 2.18 | 3.11–3.13 | EOL Dec 2025 |
| 12 | 2.19 | 3.11–3.13 | EOL Dec 2025 |
| 13 | 2.20 | 3.12–3.14 | Unmaintained (EOL) |
| 14 | 2.21 | 3.12–3.14 | EOL Dec 2026 |
| 15 | 2.22 | 3.13–3.14 | Current |

ansible-core support ends: 2.20 May 2027, 2.21 Nov 2027, 2.22 about May 2028.

Support windows are *tested-against*, not enforced — `requires-python` is a
floor only (no upper-bound pin or runtime guard).

https://docs.ansible.com/projects/ansible/latest/reference_appendices/release_and_maintenance.html

## Appendix B: Role dependency landscape

A previous contributor, pvisweswar, attempted this upgrade
([SAAS-14998](https://dimagi.atlassian.net/browse/SAAS-14998) /
[SAAS-16650](https://dimagi.atlassian.net/browse/SAAS-16650)) and stalled on
unmaintained standalone Galaxy roles — chiefly the monitoring stack. The
artifacts are still open and may be useful prior art:

- [#6209](https://github.com/dimagi/commcare-cloud/pull/6209) /
  [#6235](https://github.com/dimagi/commcare-cloud/pull/6235) ("changes for
  ansible upgrade 9.1.0 / 9.2.0", branches `ansible/upgrade`,
  `ansible/upgrade-9.2.0`) — the `include:` → `include_tasks:` and
  module-shorthand cleanups (overlaps #18–19 here).
- [#6520](https://github.com/dimagi/commcare-cloud/pull/6520) /
  [#6524](https://github.com/dimagi/commcare-cloud/pull/6524) ("Upgrading
  Ansible dependency for cloudalchemy.prometheus / node_exporter",
  [SAAS-16650](https://dimagi.atlassian.net/browse/SAAS-16650)) — the attempt to
  move the monitoring roles forward. #6524 bumps node_exporter "0.21.5 → 0.21.5"
  — a no-op, because the role is frozen at its final release. That dead end is
  what motivates removing the monitoring install outright (#5) instead of
  upgrading it.

**Maintenance audit of every dependency in `ansible/requirements.yml`** (checked
against GitHub archived flag + last push, June 2026):

| Dependency | Repo | State | Last activity | Verdict |
|--|--|--|--|--|
| `cloudalchemy.prometheus` | cloudalchemy/ansible-prometheus | **ARCHIVED 2023-03** | rel 4.0.0 (2021-05) | **DEAD** → removed with the Prometheus install automation (#5) |
| `cloudalchemy.alertmanager` | cloudalchemy/ansible-alertmanager | **ARCHIVED 2023-03** | rel 0.19.1 (2020-09) | **DEAD** → removed (#5) |
| `cloudalchemy.grafana` | cloudalchemy/ansible-grafana | **ARCHIVED 2023-05** | rel 0.17.0 (2020-03) | **DEAD** → removed (#5) |
| `cloudalchemy.node_exporter` | cloudalchemy/ansible-node-exporter | **ARCHIVED 2023-03** | rel 2.0.0 (2021-04) | **DEAD** → removed (#5) |
| `bdellegrazie.postgres_exporter` | bdellegrazie/ansible-role-postgres_exporter | stale | 2022-12 | transitive dep of `dimagi.commcare_prometheus.postgres_exporter` — removed with it (#5) |
| `gantsign.golang` | gantsign/ansible-role-golang | active | rel 3.5.0 (2025-04) | transitive dep of the collection's Go-exporter roles — removed with it (#5); only the monitoring stack used it |
| `dimagi.commcare_prometheus` | dimagi/commcare-prometheus | Dimagi, stale | rel 0.1.10 (**2020-10**) | only consumed by `deploy_prometheus.yml` → removed (#5) |
| `DavidWittman.redis` | DavidWittman/ansible-redis | semi-active | rel 1.2.12 (2024-01), 57 open issues | re-test on target core; bump if needed (#27) |
| `sansible.logstash` | sansible/logstash | low activity | v2.4.4 | vendored and merged into `roles/logstash` (#7032), with its deps `sansible.java` (#7027) and `sansible.users_and_groups` (#7026) |
| `andrewrothstein.couchdb` | andrewrothstein/ansible-couchdb | maintained | 2024-06 (SHA-pinned, no releases) | removed, unused (#7046) |
| `andrewrothstein.couchdb-cluster-*` | dimagi/ansible-couchdb-cluster | Dimagi fork | 2023-03 (SHA-pinned) | `-apt` inlined as `roles/couchdb2-config`, `-src` removed (#7046) |
| `tmpreaper` (`ANXS/tmpreaper`) | ANXS/tmpreaper | **DEAD** | **2017-07** | trivial role — vendor or replace (#15) |
| `ansible-logrotate` | nickhammond/ansible-logrotate | **DEAD** | **2018-10** (v0.0.5) | trivial role — vendor or replace (#16) |
| `dimagi.commcare_logstash` | dimagi/commcare-logstash | Dimagi | 2022-01 (0.9.5) | vendored into `roles/logstash` (#7032) |
| `community.general` | (collection) | active | pinned 7.4.0 | pinned 14.1.0 in `galaxy/requirements.yml`, the version Ansible 15 bundles (SAAS-20657, SAAS-20679) |

## Appendix C: Module coverage and test priority

First traced against `master` on 2026-10-12; updated 2026-11-17 for the
coverage tickets merged since. Two checks run role code:

- **Molecule** runs in CI on every PR. Scenarios exist for swap, datadog,
  http_proxy, chaos, cloudwatch_logs, backups, ecryptfs, commcare-audit
  ([SAAS-20359](https://dimagi.atlassian.net/browse/SAAS-20359)),
  kinesis_agent ([SAAS-20360](https://dimagi.atlassian.net/browse/SAAS-20360)),
  deploy_hq (`deploy_hq.default`, `deploy_hq.no_shared_dir`;
  [SAAS-20363](https://dimagi.atlassian.net/browse/SAAS-20363)),
  `postgresql_base.remote_dbs`
  ([SAAS-20371](https://dimagi.atlassian.net/browse/SAAS-20371)),
  `formplayer.rollback`
  ([SAAS-20372](https://dimagi.atlassian.net/browse/SAAS-20372)) and
  `ecryptfs.datavol`
  ([SAAS-20373](https://dimagi.atlassian.net/browse/SAAS-20373)). The vendored
  roles added `sansible_java.default` (#7027) and `logstash.default` (#7032);
  `couchdb2-config.default` came with #7046.
  keystore is Won't Fix (one `copy` task). pg_repack and sentry are Won't Fix
  (see below).
- **Vagrant** runs `deploy-stack` against `environments/development` on Ubuntu
  22.04 ([SAAS-19959](https://dimagi.atlassian.net/browse/SAAS-19959),
  [SAAS-20034](https://dimagi.atlassian.net/browse/SAAS-20034)). It is run by
  hand, not in CI. Development has a postgres primary and standby with a
  replication slot, and a shared-directory host with NFS clients. Since
  [SAAS-20370](https://dimagi.atlassian.net/browse/SAAS-20370) it also sets
  `project_db`, `repeaters` and `form_processing.proxy`. It has no
  `remote_postgresql` hosts.
- **pytest** covers the custom modules `setup_virtualenv`, `clean_releases`,
  `git_setup_release`, `ec2_instance_state` and `monit_tmp`
  ([SAAS-20374](https://dimagi.atlassian.net/browse/SAAS-20374)).

A module counts as covered when at least one check runs a task that uses it.
Covering a module does not mean every role's use of it is covered. Task
gating was resolved against the development inventory and vars for the
postgresql, postgresql_base, formplayer, shared_dir, ecryptfs and ufw roles;
the rest of the Vagrant rows are at role level.

**Molecule runs:** `apt`, `apt_key`, `apt_repository`, `command`, `copy`,
`cron`, `fail`, `file`, `get_url`, `git` (against a fake `git` binary),
`git_config`, `lineinfile`, `service`, `set_fact`, `shell`, `stat`, `sysctl`,
`template`, and the include/import modules. Since the Appendix C priority
tickets it also runs `synchronize` (fake `rsync`) and `yarn` (fake `yarn`) in
deploy_hq; `postgresql_user`, `postgresql_privs`, `postgresql_db`,
`postgresql_ext` and `postgresql_query` in `set_up_dbs.yml` against a real
postgres container with `db_is_remote: yes`; `supervisorctl` (fake binary) in
formplayer rollback; and `filesystem` in ecryptfs with `datavol_device` set.

### Modules only Vagrant runs

After a ticket in #10–25 changes one of these, the check is `deploy-stack` on
Vagrant, and it runs with no failed tasks.

| Module | Where Vagrant runs it |
|--|--|
| `postgresql_set`, `pg_replication_slot` (custom), `locale_gen` | postgresql_base on the primary |
| `postgresql_lang`, `postgresql_ext` | postgresql (pghashlib extension; plproxy since SAAS-20370) |
| `add_host` | `host_group_aliases.yml` |
| `ufw` | `deploy_common.yml` (`ufw: state=disabled`) |
| `authorized_key`, `getent`, `group`, `user` | bootstrap-users |
| `user`, `group`, `systemd` | kafka, zookeeper, elasticsearch, nginx, shared_dir, commcarehq |
| `hostname`, `pam_limits`, `timezone`, `replace` | common |
| `mount` | shared_dir NFS clients (`setup_client.yml`) |
| `snap`, `pip` | common_installs; `pip` also python, supervisor, elasticsearch |
| `blockinfile` | commcarehq, couchdb2 |
| `uri` | couchdb2 |
| `wait_for` | elasticsearch |
| `monit` | couchdb2, pgbouncer, postgresql_base, redis |
| `package_facts`, `debconf` | couchdb2-preinstall |
| `service_facts` | pgbouncer |
| `assemble`, `package` | haproxy |
| `alternatives` | java |
| `npm`, `find` | nodejs; `find` also formplayer |
| `unarchive` | elasticsearch, kafka, zookeeper, haproxy, postgresql |
| `django_manage` | `migrate_on_fresh_install.yml` |
| `git_setup_release` (custom) | commcarehq |

### Modules neither check runs

| Module | Role or playbook | Why it doesn't run | Ticket |
|--|--|--|--|
| `lvg`, `lvol` (and `filesystem` for lvm) | lvm | no environment has an `lvm` group | #12 |
| `apache2_module` | lpar2rrd | `lpar2rrd_agent_enabled` is unset in every environment | #12 |
| `group_by`, `setup` | upgrade_warning | not part of `deploy-stack` | — |
| `async_status` | postgresql_base `standby_progress.yml` | only `setup_pg_standby.yml` runs it | — |
| `expect` | `deploy_netvault.yml` | not part of `deploy-stack` | — |

The rows for `synchronize`, `yarn`, `postgresql_query`, `postgresql_lang`,
`supervisorctl`, `filesystem` (ecryptfs) and `monit_tmp` were removed after the
priority tickets below covered them. `pg_repack`'s and sentry's own uses of
`postgresql_query` / `supervisorctl` still don't run; both are Won't Fix.

`setup_virtualenv`, `clean_releases`, `git_setup_release` and
`ec2_instance_state` have pytest tests in `tests/test_deploy/` and
`tests/test_ec2_instance_state.py`, so they need no Molecule coverage.
`monit_tmp` now has them too (`tests/test_deploy/test_monit_tmp.py`).
`pg_replication_slot` has no pytest tests. `django_user` is not used anywhere
and can be deleted.

### Paths Vagrant skips in roles it runs

These roles count as Vagrant-covered, but the paths that production uses most
don't run in development.

| Path | Gate | Used by | What doesn't run |
|--|--|--|--|
| Remote DB setup (RDS) in `deploy_postgres.yml` | `remote_postgresql` group | production, staging, eu, india, backup-production | every `postgresql_*` task in `set_up_dbs.yml` with `db_is_remote: yes`; covered by Molecule `postgresql_base.remote_dbs` ([SAAS-20371](https://dimagi.atlassian.net/browse/SAAS-20371)) |
| ufw rules | `ufw_private_interface` | backup-production | the ufw role's tasks |

The project_db, repeaters and plproxy rows were removed: development sets them
since [SAAS-20370](https://dimagi.atlassian.net/browse/SAAS-20370), so Vagrant
runs those paths.

### Priority before #10–25

All five items are done (2026-10-20).

1. **deploy_hq static files
   ([SAAS-20363](https://dimagi.atlassian.net/browse/SAAS-20363)).** The only
   place `synchronize` and `yarn` run, and #11 moves `synchronize` to
   ansible.posix.
2. **Postgres production paths.** Add `project_db`, `repeaters` and a
   `form_processing.proxy` to `environments/development/postgresql.yml` so
   `deploy-stack` runs `postgresql_query`, `postgresql_lang`, the plproxy
   extension and the project_db `postgresql_user` task. The project_db path
   also needs `PGBOUNCER_AUTH_PASSWORD` and `PROJECTDB_USERS_PASSWORD` set for
   development. This costs no new test code
   ([SAAS-20370](https://dimagi.atlassian.net/browse/SAAS-20370)). The RDS path
   (`db_is_remote: yes`) still needs its own check: a Molecule scenario that
   runs only `set_up_dbs.yml` against a local postgres
   ([SAAS-20371](https://dimagi.atlassian.net/browse/SAAS-20371)). #10's
   acceptance names both.
3. **formplayer `rollback.yml`
   ([SAAS-20372](https://dimagi.atlassian.net/browse/SAAS-20372)).** Covers
   `supervisorctl`. Rollback is an emergency path, so a break would surface at
   a bad time.
4. **ecryptfs with `datavol_device`
   ([SAAS-20373](https://dimagi.atlassian.net/browse/SAAS-20373)).** Covers
   `filesystem` by adding a case to the existing ecryptfs scenario, with the
   partition, format and mount binaries stubbed.
5. **`monit_tmp` pytest test
   ([SAAS-20374](https://dimagi.atlassian.net/browse/SAAS-20374)).** A Python
   test like those in `tests/test_deploy/` is cheaper than running the
   pg_upgrade playbooks.

Lower priority:

- **deploy_hq migrations and commission_hosts
  ([SAAS-20364](https://dimagi.atlassian.net/browse/SAAS-20364)), Won't
  Fix.** No uncovered modules, but its block/rescue and conditionals are
  exposed to the #21 changes. The `deploy_hq.default` scenario
  ([#7001](https://github.com/dimagi/commcare-cloud/pull/7001)) runs the
  migrations step. commission_hosts is not covered; staging deploys during the
  version bumps exercise it.

Not worth a scenario:

- **pg_repack ([SAAS-20361](https://dimagi.atlassian.net/browse/SAAS-20361)),
  Won't Fix.** No modules that item 2 doesn't cover. Staging runs it, so a
  break shows up there.
- **sentry ([SAAS-20365](https://dimagi.atlassian.net/browse/SAAS-20365)),
  Won't Fix.** No environment uses it, and item 3 covers `supervisorctl`, its
  only uncovered module.

- **deploy_hq release setup
  ([SAAS-20362](https://dimagi.atlassian.net/browse/SAAS-20362)), Won't
  Fix.** It uses only covered modules and pytest-tested custom modules, and
  the `deploy_hq.default` scenario
  ([#7001](https://github.com/dimagi/commcare-cloud/pull/7001)) runs it anyway.
- **lvm, ufw, lpar2rrd, upgrade_warning, keepalived, aws-efs, ebsnvme,
  devops_scripts.** They need real block devices or netfilter, are dead code,
  run across the whole inventory, or use only covered modules. Lint and
  syntax checks (#6) cover them.
- **Roles Vagrant runs**, including postgresql_base, common, bootstrap-users
  and pgbouncer, apart from the paths in item 2. A Molecule scenario would
  duplicate Vagrant.
- **Postgres maintenance playbooks** (`setup_pg_standby.yml`,
  `promote_pg_standby.yml`, `pg_upgrade_*.yml`). They are multi-host and need
  real data, so they fit Molecule poorly. Development already has a
  `pg_standby` host: run `setup_pg_standby.yml` and `promote_pg_standby.yml`
  on Vagrant as part of #26, #29 and #30.

---

## Notes

- **Depends** should be encoded as ticket links in the ticket description.
- **Acceptance** should include ticket links where appropriate.
- **Verification layers:** lint + syntax (CI, #6); Molecule converge/idempotence
  (#8, #9); Vagrant + `tests/cloud/` full-stack (#7, #32); pytest CLI suite on
  the target Python/core. Vagrant `deploy-stack` is also the check during
  #10–25 for roles with no Molecule scenario (Appendix C). "Full suite" in the
  version bumps (#26–31) means all of these: lint + syntax, Molecule, pytest,
  and a Vagrant `deploy-stack` run plus `setup_pg_standby.yml` and
  `promote_pg_standby.yml` on Vagrant.
- **Local constraint:** ansible is never run on the dev machine — bumps are
  validated in CI and on Vagrant/Docker targets only.
- **Open questions:** confirm...
  - 14.x has a stable collection set at execution.
  - **Decided: depend on `ansible-core` instead of the `ansible`
    package.** Ticket:
    [SAAS-20657](https://dimagi.atlassian.net/browse/SAAS-20657), PR
    [#7080](https://github.com/dimagi/commcare-cloud/pull/7080). The notes
    below are the case made before the decision.
    - Support windows: the `ansible` package has no LTS. Only its newest
      major version is maintained, and a new one ships about every 6 months:
      Ansible 14 is EOL in Dec 2026, now that 15 (core 2.22) is out. Each
      ansible-core version is supported for about 18 months (2.21: May 2026 –
      Nov 2027; 2.22: Nov 2026 – about May 2028). Pinning core would let us
      upgrade about once a year and stay supported.
    - Precedent (checked 2026-12-03):
      - OpenStack-Ansible, the closest match (a large deployment repo used by
        operators who upgrade rarely), pins `ansible-core==2.21.3` in
        `scripts/bootstrap-ansible.sh` and its collections in
        `ansible-collection-requirements.yml`. Use it as the reference for the
        switch.
      - Red Hat's Ansible Automation Platform ships ansible-core plus
        `ansible-builder` images, each declaring a core version and a
        `requirements.yml` of collections.
      - ansible-lint and Molecule depend on `ansible-core`, not `ansible`.
      - ceph-ansible pins a core range (`ansible-core>=2.16,<2.22`).
      - Counter-example: Kubespray pins the package (`ansible==14.6.0`).
        Pinning the package leads to drifting past EOL between upgrades,
        which is how this repo ended up on Ansible 4.
    - Proposal: an exact `ansible-core` pin in `pyproject.toml` plus exact
      collection versions in `requirements.yml`, so every operator runs the
      one combination we tested. As built: `ansible-core~=2.17.14` (patch
      releases only, exact version in `uv.lock`) and exact collection pins,
      which `uv sync` installs.
    - Cost: we own the collection list. #10, #11 and #13 already cover most of
      it (`community.postgresql`, `ansible.posix`, and the audit), plus
      `community.general`, `amazon.aws` (`cchq_aws_secret.py`) and
      `ansible.utils` (`ipaddr`).
    - Python: each core drops its oldest controller Python (2.22 needs 3.13+),
      so expect a Python step about every other core upgrade.
    - The target is now core 2.22 on Python 3.14 (#29–31, #34). Reached on
      Python 3.13.
    - Collection pins are updated by hand with each core upgrade, to the
      versions the matching `ansible` release bundles (major = core minor −
      7). The comment in `galaxy/requirements.yml` describes how.
    - Source: https://docs.ansible.com/ansible/latest/reference_appendices/release_and_maintenance.html
  - ~~whether `community.general 7.4.0` needs bumping in lockstep with the
    cores~~ — **resolved:** no; #26 drops the pin and uses the bundled version.
  - ~~whether we need to maintain prometheus/grafana automation at all~~ —
    **resolved:** no; #5 removes it and documents operator-managed Prometheus.
  - add an Ansible 11 stop only if the SSH/Windows or docker-default changes
    prove relevant (unlikely — commcare-cloud targets Linux).
