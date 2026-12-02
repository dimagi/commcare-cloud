# CouchDB

CommCare HQ stores many of its documents in a CouchDB cluster. CouchDB runs on
each host in the `couchdb2` inventory group.

## Resources

- [Rolling Upgrade of CouchDB Nodes](../changelog/0098-couchdb-upgrade.md)
- CouchDB documentation:
  - [Cluster upgrades](https://docs.couchdb.org/en/stable/install/upgrading.html#cluster-upgrades),
    which is a rolling restart that upgrades each node
  - [Maintenance mode](https://docs.couchdb.org/en/stable/cluster/sharding.html#set-the-target-node-to-true-maintenance-mode)
  - [Monitoring internal replication](https://docs.couchdb.org/en/stable/cluster/sharding.html#monitor-internal-replication-to-ensure-up-to-date-shard-s)

## Restarting CouchDB

Never restart every node of a cluster at once if downtime cannot be tolerated.
Instead, restart one node at a time, as described below.

When `deploy-stack` changes CouchDB's config on a cluster with more than one
node, it does not restart CouchDB. Instead it prints a warning to do a rolling
restart.

A single-node CouchDB, such as in a development environment, is restarted by
`deploy-stack` when its config changes. To restart it by hand, run
`cchq <env> service couchdb2 restart`. CouchDB is unavailable during the
restart.

### Rolling restart

#### Before you start

1. Set these variables on the control machine where you will be running this
   procedure. `15984` is the default `couchdb2_port`. Change it if your
   environment uses a different port.

   ```sh
   env=<env>
   username=$(cchq $env secrets view COUCH_USERNAME)
   password=$(cchq $env secrets view COUCH_PASSWORD)
   ```

2. If CouchDB is behind an AWS load balancer (the `couchdb2_alb` inventory
   group), get the ARN of its target group. The target group has the same name
   as the load balancer, for example `couch-alb-<env>`. Run the `aws` commands on
   this page with credentials for the environment's AWS account (see
   `cchq <env> aws-sign-in`).

   ```sh
   tg_arn=$(aws elbv2 describe-target-groups --names couch-alb-$env \
     --query 'TargetGroups[0].TargetGroupArn' --output text)
   ```

3. Stop the pillows that read CouchDB change feeds:

   ```sh
   cchq $env service pillowtop stop --only=AppDbChangeFeedPillow,DefaultChangeFeedPillow,DomainDbKafkaPillow,UserGroupsDbKafkaPillow
   ```

#### For each node, one at a time

1. Set the node to restart. `instance_id` is the node's `ec2_instance_id` in
   the inventory. It is only needed with a load balancer.

   ```sh
   node=<NODE_IP>
   instance_id=<EC2_INSTANCE_ID>
   couch="http://${username}:${password}@${node}:15984"
   ```

2. Check that every node is connected to the cluster. This prints `true` when
   they are:

   ```sh
   curl -s $couch/_membership | jq '(.all_nodes | sort) == (.cluster_nodes | sort)'
   ```

   With a load balancer, also check that every target is `healthy`:

   ```sh
   aws elbv2 describe-target-health --target-group-arn $tg_arn \
     --query 'TargetHealthDescriptions[].[Target.Id,TargetHealth.State]' --output table
   ```

3. Record the internal replication jobs on every node. Step 9 waits until the
   counts return to these numbers. They may not be 0 on a busy cluster.

   ```sh
   for n in $(curl -s $couch/_membership | jq -r '.cluster_nodes[]'); do
     echo "$n $(curl -s $couch/_node/$n/_system | jq .internal_replication_jobs)"
   done
   ```

4. With a load balancer, take the node out of it. The `wait` command returns
   once in-flight requests have finished. That takes up to the target group's
   deregistration delay, which is 5 minutes by default.

   ```sh
   aws elbv2 deregister-targets --target-group-arn $tg_arn --targets Id=$instance_id
   aws elbv2 wait target-deregistered --target-group-arn $tg_arn --targets Id=$instance_id
   ```

5. Put the node in maintenance mode. A node in maintenance mode does not serve
   clustered requests for its shards. The setting is saved in CouchDB's config,
   so it stays on through the restart. That keeps the node from serving data
   until it has caught up in step 9.

   ```sh
   curl -X PUT $couch/_node/_local/_config/couchdb/maintenance_mode -d '"true"'
   curl -s $couch/_up
   ```

   `_up` returns `{"status":"maintenance_mode"}`.

   The load balancer's health check requests `/`, which ignores maintenance
   mode. That is why step 4 takes the node out of the load balancer.

6. Restart CouchDB on the node:

   ```sh
   cchq $env service couchdb2 restart --only=couchdb2 --limit=$node
   ```

7. Wait for CouchDB to respond. `_up` returns 404 in maintenance mode, so this
   checks `/` instead:

   ```sh
   until curl -sf $couch/ > /dev/null; do sleep 3; done
   ```

8. Run the membership check from step 2 again until it prints `true`.

9. Run the loop from step 3 again until each node's count is at or below the
   count you recorded. Internal replication copies the writes the node missed
   while it was down. Until it catches up, the node's copies of its shards are
   behind.

10. Take the node out of maintenance mode. `_up` then returns
    `{"status":"ok"}`.

    ```sh
    curl -X PUT $couch/_node/_local/_config/couchdb/maintenance_mode -d '"false"'
    curl -s $couch/_up
    ```

11. With a load balancer, put the node back in and wait until it is healthy:

    ```sh
    aws elbv2 register-targets --target-group-arn $tg_arn --targets Id=$instance_id
    aws elbv2 wait target-in-service --target-group-arn $tg_arn --targets Id=$instance_id
    ```

#### After the last node

1. Start the pillows:

   ```sh
   cchq $env service pillowtop start --only=AppDbChangeFeedPillow,DefaultChangeFeedPillow,DomainDbKafkaPillow,UserGroupsDbKafkaPillow
   ```

2. Check that services are working:

   ```sh
   cchq $env django-manage check_services
   ```
