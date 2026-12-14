---
title: 'Backup guide'
linkTitle: 'Backup guide'
weight: 50
description: 'Back up and restore CVAT data with Docker Compose or Kubernetes.'
aliases:
- /docs/administration/advanced/backup_guide/
products:
  - community
  - enterprise
---

Choose [Docker Compose](#docker-compose) or [Kubernetes](#kubernetes) for your deployment.
Keep backup files private. They can contain user data and secret keys.

## Docker Compose

### About CVAT data volumes

Docker volumes are used to store all CVAT data:

- `cvat_db`: PostgreSQL database files, used to store information about users, tasks, projects, annotations, etc.
  Mounted into `cvat_db` container by `/var/lib/postgresql/data` path.

- `cvat_data`: used to store uploaded and prepared media data.
  Mounted into `cvat` container by `/home/django/data` path.

- `cvat_keys`: used to store the [Django secret key](https://docs.djangoproject.com/en/5.2/ref/settings/#std-setting-SECRET_KEY).
  Mounted into `cvat` container by `/home/django/keys` path.

- `cvat_logs`: used to store logs of CVAT backend processes managed by the supervisord service.
  Mounted into `cvat` container by `/home/django/logs` path.

- `cvat_events_db`: this volume is used to store Clickhouse database files.
  Mounted into `cvat_clickhouse` container by `/var/lib/clickhouse` path.

### Back up CVAT data {#how-to-backup-all-cvat-data}

Skip the `cvat_clickhouse` commands during backup and restore if you disabled ClickHouse.
Stop all CVAT containers before taking the backup.

```shell
docker compose stop
```

Please don't forget to include all the compose config files that were used in the `docker compose` command
using the `-f` parameter.

Backup data:

```shell
mkdir backup
docker run --rm --name temp_backup --volumes-from cvat_db -v $(pwd)/backup:/backup ubuntu tar -czvf /backup/cvat_db.tar.gz /var/lib/postgresql/data
docker run --rm --name temp_backup --volumes-from cvat_server -v $(pwd)/backup:/backup ubuntu tar -czvf /backup/cvat_data.tar.gz /home/django/data
docker run --rm --name temp_backup --volumes-from cvat_clickhouse -v $(pwd)/backup:/backup ubuntu tar -czvf /backup/cvat_events_db.tar.gz /var/lib/clickhouse
```

Make sure the backup archives have been created, the output of `ls backup` command should look like this:

```shell
ls backup
cvat_data.tar.gz  cvat_db.tar.gz  cvat_events_db.tar.gz
```

#### Back up the Django keys

To preserve the Django secret key, archive the keys volume while the containers are still stopped.
Use the same directory as for the other archives.

```shell
docker run --rm --volumes-from cvat_server:ro -v "$PWD/backup:/backup" ubuntu \
  tar -czf /backup/cvat_keys.tar.gz -C /home/django/keys .
```

### Restore CVAT from backup {#how-to-restore-cvat-from-backup}

**Warning: use exactly the same CVAT version to restore DB. Otherwise
it will not work because between CVAT releases the layout of DB can be
changed. You always can upgrade CVAT later. It will take care to migrate
your data properly internally.**

On a new host, follow the
{{< ilink "/docs/administration/community/basics/installation#quick-installation-guide" "installation guide" >}}
up to the first `docker compose up` command. **Stop before starting CVAT.**
Use your deployment's Compose files and options to create the containers and empty volumes
without initializing the databases or generating new keys.

```shell
docker compose create
```

If the containers already exist, stop them before restoring.

```shell
docker compose stop
```

#### Restore the volume archives

Check that the destination volumes are empty before extracting the archives. If they contain
data, prepare separate empty volumes and recreate the destination containers with those volumes.
Run the following commands on the destination host.

```shell
cd <path_to_backup_folder>
docker run --rm --name temp_backup --volumes-from cvat_db -v $(pwd):/backup ubuntu bash -c "cd /var/lib/postgresql/data && tar -xvf /backup/cvat_db.tar.gz --strip 4"
docker run --rm --name temp_backup --volumes-from cvat_server -v $(pwd):/backup ubuntu bash -c "cd /home/django/data && tar -xvf /backup/cvat_data.tar.gz --strip 3"
docker run --rm --name temp_backup --volumes-from cvat_clickhouse -v $(pwd):/backup ubuntu bash -c "cd /var/lib/clickhouse && tar -xvf /backup/cvat_events_db.tar.gz --strip 3"
```

If you backed up the Django keys, restore them from the same directory.

```shell
docker run --rm --volumes-from cvat_server -v "$PWD:/backup:ro" ubuntu \
  tar -xzf /backup/cvat_keys.tar.gz -C /home/django/keys
```

#### Start CVAT

Return to your deployment directory and use your usual Compose files and options to start CVAT.
For a default Community installation, run the following command.

```shell
docker compose up -d
```

## Kubernetes

For a {{< ilink "/docs/administration/community/advanced/upgrade_guide" "Helm chart upgrade" >}} or
{{< ilink "/docs/administration/enterprise/migrate-from-community#kubernetes-with-helm" "migration to Enterprise" >}},
complete the linked section and return to the guide you came from.
Keep CVAT in maintenance mode until you have verified the restored data.

| Data | Back up | Restore |
| --- | --- | --- |
| Media and Django keys | [Archive the backend files](#back-up-the-backend-volume) | [Extract the archive](#restore-the-backend-volume) |
| PostgreSQL | [Create a database dump](#back-up-postgresql) | [Restore to an empty database](#restore-postgresql) |
| ClickHouse | [Export events](#back-up-clickhouse) | [Restore events](#restore-clickhouse) |
| Standalone Redis | [Save an RDB snapshot](#back-up-redis) | [Load the snapshot](#restore-redis) |

### Before you begin

Use the chart and original values for the installed edition and version when running Helm.
For [Community](#put-cvat-into-maintenance-mode), use `helm-chart`.
For [Enterprise](#put-enterprise-into-maintenance-mode), use `cvat_enterprise`.
Both editions use the database migration manifests from the matching Community `helm-chart`
directory. Run the `kubectl apply` commands from that directory.

Set `CVAT_NAMESPACE` and `CVAT_RELEASE` to the source namespace and release name.
The Community examples assume both are `cvat`.
Use the variables from the guide you are following. If you back up both databases in the
same shell, set `MIGRATION_POD` to the appropriate pod before each backup and restore.

| Variable | Value for the example deployment |
| --- | --- |
| `CLICKHOUSE_POD` | `cvat-clickhouse-shard0-0` |
| `REDIS_POD_NAME` | `cvat-redis-master-0` |
| `MIGRATION_POD` | `postgres-migration-dump` for PostgreSQL, `clickhouse-migration-dump` for ClickHouse |

Use a separate volume for each database dump. The PostgreSQL and ClickHouse manifests each
create a temporary persistent volume claim (PVC) and a client pod in the source namespace.
Check the storage class, capacity (20 GiB by default), service names and secret references
before applying a manifest. Use an empty volume for each new backup. The ClickHouse pod reuses
a completed dump if one is already present.

Keep the migration pods and their volumes until you have verified the restore.
The `kubectl cp` commands use relative paths. Run them from a private backup directory
outside the chart, or specify an absolute path for the local copy. Return to the chart
directory for the Helm commands.

### Put CVAT into maintenance mode

**Community only.** For an existing Enterprise release, follow
[Put Enterprise into maintenance mode](#put-enterprise-into-maintenance-mode).

Wait for imports, exports and other background jobs to finish. Use the current Community chart
and the original values files in their original order. Apply `values-maintenance.yaml` last.

```shell
cd your_cvat_helm_chart_directory

helm upgrade \
  --namespace "$CVAT_NAMESPACE" \
  "$CVAT_RELEASE" \
  . \
  -f your-cvat-values.yaml \
  -f values-maintenance.yaml
```

Wait until the frontend, server, initializer and worker pods have terminated. Leave the databases
running. If you are backing up ClickHouse, leave Vector running until it has sent all buffered events.

### Stop Vector

**Community only.** For an existing Enterprise release, follow
[Put Enterprise into maintenance mode](#put-enterprise-into-maintenance-mode).

Check the Vector logs and wait for it to finish sending buffered events to ClickHouse.
Then apply the additional analytics maintenance values.

```shell
helm upgrade \
  --namespace "$CVAT_NAMESPACE" \
  "$CVAT_RELEASE" \
  . \
  -f your-cvat-values.yaml \
  -f values-maintenance.yaml \
  -f values-maintenance-analytics.yaml
```

Confirm that Vector has stopped and that the source ClickHouse pod remains
ready.

```shell
kubectl get pod \
  --namespace "$CVAT_NAMESPACE" \
  "$CLICKHOUSE_POD"
```

Do not create the final dump until all analytics writers have stopped.

### Prepare Enterprise maintenance values

Place the unpacked Enterprise chart (`cvat_enterprise`) and the matching Community chart
(`helm-chart`) in the same directory. Save the following script there as
`prepare-enterprise-maintenance.sh`. If analytics is disabled, set `analytics=false` in the
script and check that `cvat.analytics.enabled` and `cvat.clickhouse.enabled` are both `false`
in your normal Enterprise values.

The script checks the maintenance files and database backup manifests before writing two
values files. Both nest the Community settings under `cvat` and set the two Enterprise
workers to zero replicas.

- `enterprise-app-maintenance.yaml` stops CVAT and lets Vector finish sending events.
- `enterprise-maintenance.yaml` also stops Vector when analytics is enabled.

```bash
set -eu
analytics=true
values=(helm-chart/values-maintenance.yaml)
manifests=(helm-chart/postgres-migration/pg-dump-pod.yaml)
if [[ "$analytics" == true ]]; then
  values+=(helm-chart/values-maintenance-analytics.yaml)
  manifests+=(helm-chart/clickhouse-migration/clickhouse-dump-pod.yaml)
elif [[ "$analytics" != false ]]; then
  echo "Set analytics to true or false" >&2
  exit 1
fi

for file in "${values[@]}" "${manifests[@]}"; do
  if [[ ! -f "$file" || ! -r "$file" || ! -s "$file" ]]; then
    echo "Missing, unreadable or empty file: $file" >&2
    exit 1
  fi
done

write_values() {
  echo 'cvat:'
  sed 's/^/  /' "$@"
  cat <<'EOF'
cvat_enterprise:
  cvat:
    backend:
      worker:
        immediate_feedback:
          replicas: 0
        analyticsreports:
          replicas: 0
EOF
}

write_values helm-chart/values-maintenance.yaml > enterprise-app-maintenance.yaml
write_values "${values[@]}" > enterprise-maintenance.yaml
```

For a new Enterprise installation, return to the
{{< ilink "/docs/administration/enterprise/migrate-from-community#prepare-enterprise-in-maintenance-mode"
  "migration guide" >}}. The next section is for an existing Enterprise release.

### Put Enterprise into maintenance mode

Wait for background jobs to finish. [Prepare the script](#prepare-enterprise-maintenance-values)
and run the commands below from the directory containing both charts. Check that
`CVAT_NAMESPACE` and `CVAT_RELEASE` identify the existing Enterprise release.
Replace `-f values.override.yml` with all its original values files and overrides in order.
Omit any `--set` options that would re-enable the initializer or override maintenance replica counts.

```shell
bash prepare-enterprise-maintenance.sh &&
  helm upgrade "$CVAT_RELEASE" ./cvat_enterprise --namespace "$CVAT_NAMESPACE" \
    -f values.override.yml -f enterprise-app-maintenance.yaml
```

Stop if the command fails. Wait until the frontend, server, initializer and worker pods have
terminated. Leave the databases running.

**Only if analytics is enabled**, check the Vector logs and wait for all buffered events
to reach ClickHouse. Then stop Vector.

```shell
helm upgrade "$CVAT_RELEASE" ./cvat_enterprise --namespace "$CVAT_NAMESPACE" \
  -f values.override.yml -f enterprise-maintenance.yaml
```

Confirm that all writers have stopped and the databases are ready before taking the backup.
After verifying the backup or restore, run `helm upgrade` with the same Enterprise chart,
`--reset-values` and all original overrides, omitting the maintenance files.

### Back up the backend volume

CVAT stores media and Django keys on a persistent volume. Backend pods mount the volume
through a PVC named `<release>-backend-data` by default.
The following commands archive the `data` and `keys` directories, omitting logs.

Set `BACKUP_DIR` to a private local directory with enough space for the archive.
Define this function to mount a volume in a temporary pod in the namespace of its PVC.
Use the same shell for the restore.

```shell
mount_backend_volume() {
  kubectl create --namespace "$1" -f - <<EOF || return 1
apiVersion: v1
kind: Pod
metadata:
  name: cvat-file-transfer
spec:
  automountServiceAccountToken: false
  containers:
    - name: transfer
      image: ubuntu:24.04
      command: ["sleep", "infinity"]
      volumeMounts:
        - name: backend
          mountPath: /backend
          readOnly: $3
  volumes:
    - name: backend
      persistentVolumeClaim:
        claimName: $2
EOF
  kubectl wait --namespace "$1" --for=condition=Ready pod/cvat-file-transfer --timeout=5m
}
```

Mount the source volume read-only, save the archive and verify that it is readable.
Stop if any command fails.

```shell
mount_backend_volume "$CVAT_NAMESPACE" "${CVAT_RELEASE}-backend-data" true
kubectl exec -n "$CVAT_NAMESPACE" cvat-file-transfer -- \
  tar -C /backend -cf - data keys > "${BACKUP_DIR:?}/backend.tar"
tar -tf "$BACKUP_DIR/backend.tar" > /dev/null
kubectl delete pod -n "$CVAT_NAMESPACE" cvat-file-transfer
```

### Restore the backend volume

Set `TARGET_NAMESPACE` and `TARGET_BACKEND_PVC` to the destination namespace and PVC name.
Keep the application stopped. Use the [mount function](#back-up-the-backend-volume) to inspect
the destination volume.

```shell
mount_backend_volume "${TARGET_NAMESPACE:?}" "${TARGET_BACKEND_PVC:?}" false
kubectl exec -n "$TARGET_NAMESPACE" cvat-file-transfer -- ls -la /backend
```

**Stop if the destination already contains `data` or `keys`.** Otherwise extract the archive
and remove the temporary pod after the transfer succeeds.

```shell
kubectl exec -i -n "$TARGET_NAMESPACE" cvat-file-transfer -- \
  tar -C /backend -xpf - < "${BACKUP_DIR:?}/backend.tar"
kubectl delete pod -n "$TARGET_NAMESPACE" cvat-file-transfer
```

### Back up PostgreSQL

After all database writers have stopped, apply the supplied PostgreSQL migration manifest.

```shell
kubectl apply \
  --namespace "$CVAT_NAMESPACE" \
  -f postgres-migration/pg-dump-pod.yaml

kubectl wait \
  --namespace "$CVAT_NAMESPACE" \
  --for=condition=Ready \
  "pod/$MIGRATION_POD" \
  --timeout=5m
```

Follow the migration pod logs.

```shell
kubectl logs \
  --namespace "$CVAT_NAMESPACE" \
  --follow "$MIGRATION_POD"
```

Wait for the following message, then stop following the logs with `Ctrl+C`.

```text
Dump saved to /backup/cvat.dump
```

Do not continue if `pg_dump` reports an error. Verify that the custom-format
dump is readable and record the source roles, database owner, and tables.

```shell
kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  pg_restore --list /backup/cvat.dump > /dev/null

kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  psql -d postgres -c 'SHOW server_version;'

kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  psql -d postgres -c '\du'

kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  psql -d postgres -c '\l'

kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  psql -d cvat -c '\dt'

kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  psql -d cvat -c \
    'SELECT pg_size_pretty(pg_database_size(current_database())) AS database_size;'
```

The source installation must contain both the `postgres` and `cvat` roles, and
the `cvat` role must own the `cvat` database. The restore steps assume this layout.
Investigate any differences before continuing.

Keep the original dump on the migration volume for the restore. Before copying it locally,
switch to a private backup directory outside the chart. Helm can package files in the chart directory.

```shell
kubectl cp \
  --namespace "$CVAT_NAMESPACE" \
  "$MIGRATION_POD:/backup/cvat.dump" \
  ./cvat.dump
```

Return to the chart directory after copying the dump.

### Restore PostgreSQL

These commands use the PostgreSQL service configured in the migration pod.
Use them only after that service points to the new, empty database.
For a separate Enterprise deployment, follow the
{{< ilink "/docs/administration/enterprise/migrate-from-community#transfer-postgresql"
  "cross-namespace restore steps" >}} instead.

Check the server version, roles and database ownership.

```shell
kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  psql -d postgres -c 'SHOW server_version;'

kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  psql -d postgres -c '\du'

kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  psql -d postgres -c '\l'

kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  psql -d cvat -c '\dt'
```

Both the `postgres` and `cvat` roles must exist, the `cvat` role must own the
`cvat` database, and the new `cvat` database must not contain application
tables before the restore.

Restore the dump as one transaction and stop on the first error.

```shell
kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  pg_restore \
    --verbose \
    --exit-on-error \
    --single-transaction \
    --dbname=cvat \
    /backup/cvat.dump
```

Do not bring CVAT back online if the restore reports an error. After a
successful restore, list the restored tables and compare them with the source
table list recorded earlier.

```shell
kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  psql -d cvat -c '\dt'
```

### Back up ClickHouse

After stopping Vector for [Community](#stop-vector) or
[Enterprise](#put-enterprise-into-maintenance-mode), apply the supplied migration manifest.
The ClickHouse client pod exports the database and table definitions and saves
the `events` table in ClickHouse Native format.

```shell
kubectl apply \
  --namespace "$CVAT_NAMESPACE" \
  -f clickhouse-migration/clickhouse-dump-pod.yaml

kubectl wait \
  --namespace "$CVAT_NAMESPACE" \
  --for=condition=Ready \
  "pod/$MIGRATION_POD" \
  --timeout=30m
```

The pod becomes ready only after the dump has completed. Follow its logs.

```shell
kubectl logs \
  --namespace "$CVAT_NAMESPACE" \
  --follow "$MIGRATION_POD"
```

Wait for the following message, then stop following the logs with `Ctrl+C`.

```text
Dump saved to /backup/cvat
```

Do not continue if the pod reports an error. The manifest deliberately fails
if `events` is not the only table in the `cvat` database. In that case, extend
the dump and restore procedure before continuing.

Verify the checksums and record the source version, table list, and row
statistics.

```shell
kubectl exec --namespace "$CVAT_NAMESPACE" "$MIGRATION_POD" -- \
  /bin/bash -ec '
    cd /backup/cvat
    sha256sum -c SHA256SUMS
    cat source-version.txt
    cat source-tables.txt
    cat source-statistics.tsv
  '
```

Keep the original dump on the migration volume for the restore. Before copying it locally,
switch to a private backup directory outside the chart. Helm can package files in the chart directory.

```shell
kubectl cp \
  --namespace "$CVAT_NAMESPACE" \
  "$MIGRATION_POD:/backup/cvat" \
  ./clickhouse-migration-backup
```

Return to the chart directory after copying the dump.

### Restore ClickHouse

Connect to the migration pod. Before restoring, confirm that `CLICKHOUSE_TARGET_HOST`
points to the intended destination.

```shell
kubectl exec \
  --namespace "$CVAT_NAMESPACE" \
  -it "$MIGRATION_POD" -- \
  /bin/bash
```

Inside the migration pod, verify the dump and create a client command for the
new ClickHouse server.

```shell
cd /backup/cvat
sha256sum -c SHA256SUMS

target_client=(
    clickhouse-client
    --host "$CLICKHOUSE_TARGET_HOST"
    --port "$CLICKHOUSE_NATIVE_PORT"
    --user "$CLICKHOUSE_USER"
    --password "$CLICKHOUSE_PASSWORD"
)

"${target_client[@]}" --query "SELECT version()"
```

The target version must match `source-version.txt`. Confirm that the target
database does not exist before restoring it.

```shell
"${target_client[@]}" \
    --query "EXISTS DATABASE ${CLICKHOUSE_DB}"
```

The command must return `0`. If it returns `1`, stop and investigate. The
restore is intended for a new empty ClickHouse installation and must not be
run twice.

Restore the database definition, table definition, and data.

```shell
"${target_client[@]}" --multiquery < database.sql
"${target_client[@]}" --multiquery < events.sql

"${target_client[@]}" \
    --query "INSERT INTO ${CLICKHOUSE_DB}.events FORMAT Native" \
    < events.native
```

Record the target statistics and compare them with the source statistics.

```shell
"${target_client[@]}" \
    --query "
        SELECT
            count() AS rows,
            min(timestamp) AS min_timestamp,
            max(timestamp) AS max_timestamp
        FROM ${CLICKHOUSE_DB}.events
        FORMAT TSVWithNames
    " > target-statistics.tsv

diff -u source-statistics.tsv target-statistics.tsv

"${target_client[@]}" \
    --query "CHECK TABLE ${CLICKHOUSE_DB}.events"

exit
```

Do not bring CVAT back online if the statistics differ or `CHECK TABLE` does
not succeed.

### Back up Redis

Connect to the source Redis pod. For example, with the default Bitnami pod name and
namespace, the command is `kubectl -n cvat exec -it cvat-redis-master-0 -- /bin/bash`.

```shell
kubectl exec --namespace "$CVAT_NAMESPACE" -it $REDIS_POD_NAME -- /bin/bash
```

Connect with the password from your Redis secret.

```shell
redis-cli -a your_password_for_redis
```

Record the database size and keyspace information. `DBSIZE` reports the number
of keys in the currently selected database; `INFO keyspace` reports all
non-empty databases.

```shell
DBSIZE
INFO keyspace
```

Create the final RDB snapshot in the Redis CLI. Check that `SAVE` returns `OK` before exiting.

```shell
SAVE
exit
exit
```

#### Copy the Redis snapshot

Keep the local copy until you have verified the migration, even if you are reusing the existing volume.
Before copying the snapshot, switch to a private backup directory outside the chart.
Helm can package files in the chart directory.

```shell
kubectl cp \
  "$CVAT_NAMESPACE/$REDIS_POD_NAME:/data/dump.rdb" \
  ./cvat-redis-dump.rdb
```

Return to the chart directory after copying the snapshot.

### Restore Redis

These commands assume a standalone CloudPirates Redis pod named `<release>-redis-0`.
Use the target release name and namespace for this step.

Connect to the new Redis pod and check its persistence settings.

```shell
NEW_REDIS_POD="$CVAT_RELEASE-redis-0"

kubectl exec --namespace "$CVAT_NAMESPACE" "$NEW_REDIS_POD" -it -- /bin/bash

redis-cli -a your_password_for_redis

CONFIG GET dir

CONFIG GET appendonly
exit
exit
```

Continue only if the data directory is `/data` and `appendonly` is `no`. When
AOF is enabled, Redis does not restore its state from the RDB file in this
procedure. By default CloudPirates Redis does not use AOF.

From the directory where you saved the snapshot, copy it into the new pod.

```shell
kubectl cp \
  ./cvat-redis-dump.rdb \
  "$CVAT_NAMESPACE/$NEW_REDIS_POD:/data/dump.rdb"
```

Return to the chart directory. Restart Redis without saving the empty database that is currently in memory.

```shell
kubectl exec --namespace "$CVAT_NAMESPACE" "$NEW_REDIS_POD" -- \
  env REDISCLI_AUTH="your_redis_password" redis-cli SHUTDOWN NOSAVE
```

The connection closes when Redis stops. Kubernetes restarts the container, and
Redis loads `/data/dump.rdb` during startup.

Wait for the pod to become ready again.

### Verify Redis

For both the RDB and volume reuse methods, check the database size and keyspace information
in the new Redis instance.

```shell
NEW_REDIS_POD="$CVAT_RELEASE-redis-0"

kubectl exec --namespace "$CVAT_NAMESPACE" "$NEW_REDIS_POD" -it -- /bin/bash

redis-cli -a your_password_for_redis

DBSIZE

INFO keyspace
```

Compare the output with the values recorded before the migration. Expiring
keys can make the counts slightly lower. Investigate large differences before
bringing CVAT back online.

Use `SCAN` for an optional key check.

```shell
SCAN 0 MATCH "rq:*" COUNT 100
```

## Additional resources

[Docker guide about volume backups](https://docs.docker.com/storage/volumes/#backup-restore-or-migrate-data-volumes)
