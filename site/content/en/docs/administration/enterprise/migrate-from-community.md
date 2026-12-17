---
title: 'Migrate from CVAT Community to CVAT Enterprise'
linkTitle: 'Migrate from Community'
description: 'Move CVAT Community data to a separate Enterprise instance with Docker Compose or Helm.'
weight: 3
products:
  - enterprise
---

Deploy Enterprise with its own storage, copy the Community data during a maintenance window,
then switch users to Enterprise after verifying the copy. Keep the original installation for rollback.

Choose the same deployment method on both sides.

- [Docker Compose](#docker-compose) uses a second Docker host.
- [Kubernetes with Helm](#kubernetes-with-helm) uses a new namespace in the same cluster.

## Before you begin

- Obtain the Enterprise images and deployment files for the **same CVAT version** as Community.
  Keep the database versions unchanged. If you need to upgrade Community first, follow the
  {{< ilink "/docs/administration/community/advanced/upgrade_guide" "upgrade guide" >}} separately.
- Give Enterprise a temporary hostname and restrict access to administrators during verification.
  Use empty volumes and separate database and Redis instances. Check any custom connection settings.
- Prepare access to the same external media, including network shares at their original mount paths
  and cloud storage. Recreate any configuration and secrets supplied outside CVAT volumes,
  including `DJANGO_SECRET_KEY` if you set it explicitly.
- Record a few project, task and job IDs to check after the move. Before taking the final backup,
  have users save their work, block new requests and let background jobs finish. Enterprise starts
  with an empty Redis queue and Kvrocks cache. Keep Community offline during verification.

## Docker Compose

1. **Prepare the Enterprise host.** Follow the
   {{< ilink "/docs/administration/enterprise/docker" "Enterprise Docker Compose guide" >}}
   until you have created `docker-compose.sh`. Set `CVAT_VERSION` to the Community release and
   `CVAT_HOST` to the temporary hostname. Create any directories used by bind mounts.
   Create the containers and volumes without starting them.

   ```shell
   ./docker-compose.sh create
   ```

1. **On the Community host**,
   {{< ilink "/docs/administration/community/advanced/backup_guide#how-to-backup-all-cvat-data"
     "back up the Docker volumes" >}}.
   Include the Django keys and transfer the entire `backup` directory securely to the Enterprise host.
1. **On the Enterprise host**,
   {{< ilink "/docs/administration/community/advanced/backup_guide#restore-the-volume-archives"
     "restore the volume archives" >}}, including the keys.
   Return to the Enterprise deployment directory and use the Enterprise script for startup.

   ```shell
   ./docker-compose.sh up -d
   ./docker-compose.sh logs -f cvat_server
   ```

   Wait for database migrations to finish. The restored database includes the Community accounts,
   so skip the superuser creation step. Continue to [verification](#verify-and-switch-over).

## Kubernetes with Helm

The example uses the standard CVAT charts with bundled databases.
It assumes a single ClickHouse shard and replica with only the `cvat.events` table.
Skip the Vector and ClickHouse steps if analytics is disabled.

Each release uses a separate backend volume and persistent volume claim (PVC).

| Resource | Community | Enterprise |
| --- | --- | --- |
| Namespace | `cvat` | `cvat-enterprise` |
| Helm release | `cvat` | `cvat-ent` |
| Backend PVC | `cvat-backend-data` | `cvat-ent-backend-data` |

### Prepare Enterprise in maintenance mode

Follow the {{< ilink "/docs/administration/enterprise/kubernetes" "Enterprise Kubernetes guide" >}}
until you have created `values.override.yml`. Stop before installing the release.
Place the unpacked `cvat_enterprise` chart and the override file alongside the Community `helm-chart` directory.
Use the chart and dependencies from your running Community release.

Request enough storage for the new backend volume with `cvat.cvat.backend.defaultStorage.size`.
The Enterprise chart nests Community settings under `cvat`. Keep the Enterprise image settings
when adapting your Community values.
The source migration pods need access to the new PostgreSQL and ClickHouse services using
the same database credentials.

If your cluster uses a registry pull secret, create the `cvat-enterprise` namespace and
provision the secret there before installation. Merge both settings below into
`values.override.yml`, replacing `registry-credentials` with the secret name and keeping
the existing `cvat` settings. The Enterprise workers use
`imagePullSecrets` and the Community subchart uses `cvat.imagePullSecrets`.

```yaml
imagePullSecrets:
  - name: registry-credentials
cvat:
  imagePullSecrets:
    - name: registry-credentials
```

{{< ilink "/docs/administration/community/advanced/backup_guide#prepare-enterprise-maintenance-values"
  "Save the Enterprise maintenance script" >}} alongside both charts. Set `analytics` in the
script to match your deployment. Run the following command as a unit from that directory.
The `&&` prevents Helm from running if a required file is missing or generation fails.

```shell
bash prepare-enterprise-maintenance.sh &&
  helm install cvat-ent ./cvat_enterprise --namespace cvat-enterprise --create-namespace \
    -f values.override.yml -f enterprise-maintenance.yaml
```

**If the command fails, leave Community running.** Check the paths and release versions.
If your Community release lacks a required file, upgrade Community separately to a release
that includes it and obtain the matching Enterprise release. The Community chart in
`v2.84.0` includes all four files for a deployment with analytics.

```shell
kubectl get pods,services,pvc --namespace cvat-enterprise
```

Leave Community running until the target databases are ready and you have confirmed that
no frontend, server, worker, initializer or Vector pods are running in `cvat-enterprise`.

### Stop Community

Keep the Community charts, StatefulSets and volumes in place for rollback.
Use the same shell throughout the migration. Create a private directory outside the chart
with enough space for the database dumps, media and keys.

```shell
cd helm-chart
export CVAT_NAMESPACE=cvat
export CVAT_RELEASE=cvat
export CLICKHOUSE_POD="${CVAT_RELEASE}-clickhouse-shard0-0"
export TARGET_NAMESPACE=cvat-enterprise
export TARGET_BACKEND_PVC=cvat-ent-backend-data
BACKUP_DIR=$(mktemp -d "$HOME/cvat-backup.XXXXXXXX")
echo "$BACKUP_DIR"
```

Review the {{< ilink "/docs/administration/community/advanced/backup_guide#before-you-begin"
  "Kubernetes backup prerequisites" >}}.
Use the current directory for the chart and pass the original Community values files in their
original order.

1. {{< ilink "/docs/administration/community/advanced/backup_guide#put-cvat-into-maintenance-mode"
     "Put Community into maintenance mode" >}}.
1. If analytics is enabled, {{< ilink "/docs/administration/community/advanced/backup_guide#stop-vector"
     "drain and stop Vector" >}}.
   Leave the databases running.

### Copy media and Django keys

1. {{< ilink "/docs/administration/community/advanced/backup_guide#back-up-the-backend-volume"
     "Back up the Community backend volume" >}}.
1. {{< ilink "/docs/administration/community/advanced/backup_guide#restore-the-backend-volume"
     "Restore the archive to the Enterprise volume" >}}
   using the `cvat-ent-backend-data` PVC in `cvat-enterprise`.

### Transfer PostgreSQL

Run the migration pod in the Community namespace. Keep it running until verification is complete.

```shell
export MIGRATION_POD="postgres-migration-dump"
```

{{< ilink "/docs/administration/community/advanced/backup_guide#back-up-postgresql"
  "Create and verify the PostgreSQL dump" >}}. Use `"$BACKUP_DIR"` as the local backup directory
for `kubectl cp`. Return here for the restore into the Enterprise namespace.

The migration pod still points to Community. Open a shell in the pod with `PGHOST` set to the
Enterprise service for this session.

```shell
kubectl exec -n "$CVAT_NAMESPACE" -it "$MIGRATION_POD" -- \
  env PGHOST=cvat-ent-postgresql.cvat-enterprise /bin/bash
```

Inside the pod, verify the target host, database owner and tables.

```shell
psql -d postgres -c '\conninfo'
psql -d postgres -c '\l'
psql -d cvat -c '\dt'
```

Proceed only if you are connected to Enterprise, the `cvat` role owns the `cvat` database
and there are no application tables. Restore the dump and compare the table list with Community.

```shell
pg_restore --verbose --exit-on-error --single-transaction --dbname=cvat /backup/cvat.dump
psql -d cvat -c '\dt'
exit
```

### Transfer ClickHouse events

Skip this section if analytics is disabled. In `clickhouse-migration/clickhouse-dump-pod.yaml`,
set `CLICKHOUSE_TARGET_HOST` to `cvat-ent-clickhouse.cvat-enterprise` before applying the manifest.
Keep `CLICKHOUSE_SOURCE_HOST` pointed at Community.

```shell
export MIGRATION_POD="clickhouse-migration-dump"
```

1. {{< ilink "/docs/administration/community/advanced/backup_guide#back-up-clickhouse"
     "Create and verify the ClickHouse dump" >}}. Use `"$BACKUP_DIR"` as the local backup
   directory for `kubectl cp`.
1. {{< ilink "/docs/administration/community/advanced/backup_guide#restore-clickhouse"
     "Restore and verify the ClickHouse data" >}}. Confirm the target hostname inside the pod
   before restoring. Return here after checking the event counts and table integrity.

### Start Enterprise

After the database checks pass, leave Community in maintenance mode. Return to the parent directory
and apply only the normal Enterprise values.

```shell
cd ..
helm upgrade cvat-ent ./cvat_enterprise --namespace cvat-enterprise --reset-values \
  -f values.override.yml --wait --wait-for-jobs --timeout 20m
kubectl get jobs,pods --namespace cvat-enterprise
```

Check that the initializer job completed and the server and workers are ready.

## Verify and switch over

1. Sign in to Enterprise with an existing Community administrator account. Check organization
   memberships, projects and tasks against the source.
1. Open a job, load several frames and check the annotations. Test media on external storage
   if applicable. Run a small export and, if enabled, check historical analytics events.
1. Configure Enterprise for the production hostname. For Compose, update `CVAT_HOST` and rerun
   `./docker-compose.sh up -d`. For Kubernetes, switch the production ingress to Enterprise.
   Point integrations to Enterprise and verify access through the production URL before reopening access.
1. Keep the Community volumes and backups until you have verified a new Enterprise backup.
   For a Kubernetes backup, set `CVAT_NAMESPACE=cvat-enterprise` and `CVAT_RELEASE=cvat-ent`.
   Follow the
   {{< ilink "/docs/administration/community/advanced/backup_guide#put-enterprise-into-maintenance-mode"
     "Enterprise maintenance procedure" >}}. Before applying the backup manifests, update
   the source database service names and secret references for `cvat-ent`.
   After verification, remove the temporary migration pods and their backup PVCs from Community.

## Roll back to Community

If verification fails, keep user traffic blocked while you switch back.

- **Docker Compose** — run `./docker-compose.sh stop` on the Enterprise host. On the Community
  host, run `docker compose start` with the original Compose files and options.
- **Kubernetes** — set `CVAT_NAMESPACE=cvat-enterprise` and `CVAT_RELEASE=cvat-ent`. Use the
  {{< ilink "/docs/administration/community/advanced/backup_guide#put-enterprise-into-maintenance-mode"
    "Enterprise maintenance procedure" >}} and leave Enterprise stopped.
  Switch back to `CVAT_NAMESPACE=cvat` and `CVAT_RELEASE=cvat`. Run `helm upgrade` for Community
  with `--reset-values` and all its original values files and overrides, omitting both maintenance files.

Verify Community before reopening access. If users have already worked in Enterprise, reconcile their
changes first. The original Community installation only has data up to the final backup.
