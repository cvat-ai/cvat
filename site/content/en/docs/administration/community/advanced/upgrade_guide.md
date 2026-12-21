---
title: 'Upgrade guide'
linkTitle: 'Upgrade guide'
weight: 60
description: 'Upgrade CVAT with Docker Compose or migrate database charts on Kubernetes.'
aliases:
- /docs/administration/advanced/upgrade_guide/
products:
  - community
---

## Upgrade guide

Note: updating CVAT from version 2.2.0 to version 2.3.0 requires additional manual actions with database data due to
upgrading PostgreSQL base image major version. See details [here](#how-to-upgrade-postgresql-database-base-image)

To upgrade CVAT, follow these steps:

- It is highly recommended backup all CVAT data before updating, follow the
  {{< ilink "/docs/administration/community/advanced/backup_guide" "backup guide" >}} and backup all CVAT volumes.

- Go to the previously cloned CVAT directory and stop all CVAT containers with:
  ```shell
  docker compose down
  ```
  If you have included
  {{< ilink "/docs/administration/community/basics/installation#additional-components" "additional components" >}},
  include all compose configuration files that are used, e.g.:
  ```shell
  docker compose -f docker-compose.yml -f components/serverless/docker-compose.serverless.yml down
  ```

- Update CVAT source code by any preferable way: clone with git or download zip file from GitHub.
  Note that you need to download the entire source code, not just the Docker Compose configuration file.
  Check the
  {{< ilink "/docs/administration/community/basics/installation#how-to-get-cvat-source-code" "installation guide" >}}
  for details.

- Verify settings:
  The installation process is changed/modified from version to version and
  you may need to export some environment variables, for example
  {{< ilink "/docs/administration/community/basics/installation#use-your-own-domain" "CVAT_HOST" >}}.

- Update local CVAT images.
  Pull or build new CVAT images, see
  {{< ilink "/docs/administration/community/basics/installation#how-to-pullbuildupdate-cvat-images"
    "How to pull/build/update CVAT images section" >}}
  for details.

- Start CVAT with:
  ```shell
  docker compose up -d
  ```
  When CVAT starts, it will upgrade its DB in accordance with the latest schema.
  It can take time especially if you have a lot of data.
  Please do not terminate the migration and wait till the process is complete.
  You can monitor the startup process with the following command:
  ```shell
  docker logs cvat_server -f
  ```

## Upgrade to v2.87.0 or later

In CVAT 2.87, the Helm subchart for Traefik was updated to v43.3.x. This version updates
the Custom Resources Definitions (CRDs) for Traefik resources. If you deploy CVAT via the Helm
chart and use Traefik as the ingress controller, then before deploying this release,
update the Traefik CRDs in your cluster by running the following:

```shell
# assuming the current directory is the CVAT source directory
cd helm-chart
helm dependency update
helm show crds . | kubectl apply --server-side --force-conflicts -f -
```

In addition, note that the value schema has changed between the version of this subchart used
by previous releases and v43. If in your deployment you set any custom values related to Traefik
(e.g. `--set traefik.[...]`), consult the
[upstream documentation](https://github.com/traefik/traefik-helm-chart/blob/v43.3.0/traefik/values.yaml)
to see if there are any changes you need to make.

## Upgrade to v2.72.0 or later

Version 2.72.0 moves CVAT application source files from `/home/django` to
`/opt/cvat`. If your deployment bind-mounts files into the application source
tree, update their container paths before starting the new version. For example,
mount a custom settings module at
`/opt/cvat/cvat_enterprise/settings/custom_settings.py` and a replacement logo
at `/opt/cvat/cvat/apps/engine/static/logo.svg`.

The CVAT data directories and `auth_config.yml` are not application source
files: they remain under `/home/django` (for example,
`/home/django/auth_config.yml`).

## How to upgrade CVAT from v2.46.0 to v2.47.0.

In version 2.47.0, CVAT upgraded the FFmpeg library it uses to split videos into frames from 4.3.1 to 8.0.
There is a small chance that some video files may not be processed differently by the new FFmpeg version.

If one of your tasks is affected, follow the guide in ./utils/ffmpeg_compatibility/README.md

## Upgrade CVAT after v2.26.0

In version 2.26.0, CVAT changed the location where the export cache is stored.
To clean up the outdated cache, run the command depending on how CVAT is deployed:

<!--lint disable no-undefined-references-->

{{< tabpane lang="shell" >}}
  {{< tab header="Docker" >}}
  docker exec -it cvat_server python manage.py cleanuplegacyexportcache
  {{< /tab >}}
  {{< tab header="Kubernetes" >}}
  cvat_backend_pod=$(kubectl get pods -l component=server -o 'jsonpath={.items[0].metadata.name}')
  kubectl exec -it ${cvat_backend_pod} -- python manage.py cleanuplegacyexportcache
  {{< /tab >}}
  {{< tab header="Development" >}}
  python manage.py cleanuplegacyexportcache
  {{< /tab >}}
{{< /tabpane >}}

<!--lint enable no-undefined-references-->

## How to upgrade CVAT from v2.2.0 to v2.3.0.

Step by step commands how to upgrade CVAT from v2.2.0 to v2.3.0.
Let's assume that you have CVAT v2.2.0 working.
```shell
docker exec -it cvat_db pg_dumpall > cvat.db.dump
cd cvat
docker compose down
docker volume rm cvat_cvat_db
export CVAT_VERSION="v2.3.0"
cd ..
mv cvat cvat_220
wget https://github.com/cvat-ai/cvat/archive/refs/tags/${CVAT_VERSION}.zip
unzip ${CVAT_VERSION}.zip && mv cvat-${CVAT_VERSION:1} cvat
unset CVAT_VERSION
cd cvat
export CVAT_HOST=cvat.example.com
export ACME_EMAIL=example@example.com
docker compose pull
docker compose up -d cvat_db
docker exec -i cvat_db psql -q -d postgres < ../cvat.db.dump
docker compose -f docker-compose.yml -f docker-compose.dev.yml -f docker-compose.https.yml up -d
```

## How to upgrade CVAT from v1.7.0 to v2.2.0.

Step by step commands how to upgrade CVAT from v1.7.0 to v2.2.0.
Let's assume that you have CVAT v1.7.0 working.
```shell
export CVAT_VERSION="v2.2.0"
cd cvat
docker compose down
cd ..
mv cvat cvat_170
wget https://github.com/cvat-ai/cvat/archive/refs/tags/${CVAT_VERSION}.zip
unzip ${CVAT_VERSION}.zip && mv cvat-${CVAT_VERSION:1} cvat
cd cvat
docker pull cvat/server:${CVAT_VERSION}
docker tag cvat/server:${CVAT_VERSION} openvino/cvat_server:latest
docker pull cvat/ui:${CVAT_VERSION}
docker tag cvat/ui:${CVAT_VERSION} openvino/cvat_ui:latest
docker compose up -d
```

## How to upgrade PostgreSQL database base image

1. It is highly recommended backup all CVAT data before updating, follow the
   {{< ilink "/docs/administration/community/advanced/backup_guide" "backup guide" >}} and backup CVAT database volume.

1. Run previously used CVAT version as usual

1. Backup current database with `pg_dumpall` tool:
   ```shell
   docker exec -it cvat_db pg_dumpall > cvat.db.dump
   ```

1. Stop CVAT:
   ```shell
   docker compose down
   ```

1. Delete current PostgreSQL’s volume, that's why it's important to have a backup:
   ```shell
   docker volume rm cvat_cvat_db
   ```

1. Update CVAT source code by any preferable way: clone with git or download zip file from GitHub.
   Check the
   {{< ilink "/docs/administration/community/basics/installation#how-to-get-cvat-source-code" "installation guide" >}}
   for details.

1. Start database container only:
   ```shell
   docker compose up -d cvat_db
   ```

1. Import PostgreSQL dump into new DB container:
   ```shell
   docker exec -i cvat_db psql -q -d postgres < cvat.db.dump
   ```

1. Start CVAT:
   ```shell
   docker compose up -d
   ```

# Migrate Redis from Bitnami to CloudPirates

This procedure applies to CVAT installations deployed with the Helm chart. It
migrates a standalone Redis instance from the Bitnami chart to the
CloudPirates chart.

The migration requires downtime. Do not start it while imports, exports,
backups, or other background jobs are running.

There are two ways to transfer the Redis data:

- Reuse the existing persistent volume claim (PVC). Use this method when the
  old and new Redis instances run in the same Kubernetes cluster and the
  existing volume can be attached to the new pod.
- Export and restore an RDB file. Use this method when a new PVC is required or
  when the storage cannot be reused directly.


## Before you begin

1. Confirm that the current Redis deployment uses the `standalone`
   architecture. This procedure does not cover Redis replication, Sentinel, or
   Redis Cluster.
1. Keep the Redis server version unchanged during the chart migration. Upgrade
   Redis itself in a separate maintenance operation after the chart migration
   has been completed and data migration is verified.
1. Check that the node or volume has enough free space for an RDB snapshot. (If you have chosen RDB dump method)

### This guide uses the following environment variables:

```shell
export CVAT_NAMESPACE="cvat"
export CVAT_RELEASE="cvat"
export REDIS_POD_NAME="cvat-redis-master-0"
```

## Put CVAT into maintenance mode

Scale the CVAT backend and frontend deployments to zero before upgrading the
Helm release. At this point the release must still use Bitnami Redis.

So we have added values-maintenance.yaml file to the chart that will scale down CVAT writers.
Please be sure that it is added last in a chain values files.
```shell
helm -n $CVAT_NAMESPACE upgrade $CVAT_RELEASE path_to_chart -f your_values_file -f values-maintenance.yaml
```

ex: `helm -n cvat upgrade cvat . -f myvalues.yaml -f values-maintenance.yaml`

The Bitnami Redis pod must remain running.

```shell
kubectl get pods --namespace "$CVAT_NAMESPACE"
```

{{< ilink "/docs/administration/community/advanced/backup_guide#back-up-redis"
  "Back up Redis" >}} before continuing with either transfer method.
Keep the local RDB snapshot even if you plan to reuse the existing PVC.

## Method 1: Reuse the existing PVC

Find the PVC the Bitnami Redis pod uses to mount its data volume.

```shell
OLD_REDIS_PVC=$(kubectl get pod \
  --namespace "$CVAT_NAMESPACE" \
  $REDIS_POD_NAME \
  -o jsonpath='{.spec.volumes[?(@.name=="redis-data")].persistentVolumeClaim.claimName}')

echo "$OLD_REDIS_PVC"
```

Do not continue if the command returns an empty value.

Find the persistent volume and check its reclaim policy:

```shell
REDIS_PV=$(kubectl get pvc \
  --namespace "$CVAT_NAMESPACE" \
  "$OLD_REDIS_PVC" \
  -o jsonpath='{.spec.volumeName}')

kubectl get pv "$REDIS_PV" \
  -o jsonpath='{.spec.persistentVolumeReclaimPolicy}{"\n"}'
```

If the policy is `Delete`, change it to `Retain` before replacing the
StatefulSet:

```shell
kubectl patch pv "$REDIS_PV" \
  --type merge \
  -p '{"spec":{"persistentVolumeReclaimPolicy":"Retain"}}'
```

Add the existing claim to your Helm chart values file.

```yaml
redis:
  persistence:
    existingClaim: "<existing-redis-pvc>"
```

The `existingClaim` setting must remain in the values file after the migration.
Removing it causes the CloudPirates StatefulSet to use a different PVC.

If you want to update file permissions on the volume because Bitnami and CloudPirates
use different user IDs, enable the CloudPirates volume-permissions init
container, provided that the cluster security policy permits it:

```yaml
redis:
  volumePermissions:
    enabled: true
```

Continue with [Prepare and install the new chart](#prepare-and-install-the-new-chart).

## Method 2: Transfer an RDB dump

Connect to the Redis pod:

```shell
kubectl exec --namespace "$CVAT_NAMESPACE" -it $REDIS_POD_NAME -- /bin/bash
```

Login to the Redis cli with your Redis password (you can find Redis password in your Redis secret)
```shell
redis-cli -a your_password_for_redis
```

Confirm the source data directory:

```shell
CONFIG GET dir
exit
exit
```

The standard Bitnami configuration returns `/data`.

{{< ilink "/docs/administration/community/advanced/backup_guide#copy-the-redis-snapshot"
  "Copy the snapshot locally" >}}.

Keep this file until the migration and the CVAT upgrade have been verified,
then continue with the next section.

## Prepare and install the new chart

Ensure that redis service name override is empty. This setting was added to ensure Bitnami Redis
compatibility, however for CloudPirates Redis the name of the service is generated by Helm helper function,
so no override is needed.

```yaml
cvat:
  backend:
    redisInmemHostOverride: ""
```

In the target CVAT version, `Chart.yaml` must refer to the CloudPirates chart:

```yaml
- name: redis
  version: "0.32.4"
  repository: https://cloudpirates-io.github.io/helm-charts
  condition: redis.enabled
```

Update the chart dependencies and check the result:

```shell
cd your_helm_chart_directory
helm dependency update
helm dependency list
```

The dependency list must contain one `redis` entry with the CloudPirates
repository and an `ok` status. An `incorrect version` status means that
`Chart.lock` or the Redis archive in the `charts` directory does not match
`Chart.yaml`.

Use the same Redis password secret and secret key that were used by the
Bitnami deployment. For the standard CVAT chart, the relevant settings are:

```yaml
redis:
  auth:
    existingSecret: "{{ .Release.Name }}-redis-secret"
    existingSecretPasswordKey: password
```

Install the new chart while keeping CVAT in maintenance mode. Include every
values file used by the existing release, in the same order, followed by the
`values-maintenance.yaml`:

```shell
cd your_cvat_helm_chart_directory

helm upgrade \
  --namespace "$CVAT_NAMESPACE" \
  "$CVAT_RELEASE" \
   . \
  -f "your-cvat-values.yaml" \
  -f "values-maintenance.yaml"
```

Wait for the CloudPirates Redis pod to become ready.

For the PVC method, continue with
[Verify the migrated data](#verify-the-migrated-data).

For the RDB method, restore the dump before verification.

## Restore the RDB dump

For the RDB method, {{< ilink "/docs/administration/community/advanced/backup_guide#restore-redis"
  "restore the RDB dump" >}}
and wait for the new Redis pod to become ready.

## Verify the migrated data

{{< ilink "/docs/administration/community/advanced/backup_guide#verify-redis"
  "Verify the Redis data" >}}
for either transfer method before bringing CVAT back online.

## Bring CVAT back online

Change `redisInmemHostOverride` to the empty value in the values.yaml file.
Otherwise, the backend will not be able to connect to the new Redis instance.
Please remember that last values file in the chain has the highest priority.

```yaml
cvat:
  backend:
    redisInmemHostOverride: ""
```

Run the upgrade again without `values-maintenance.yaml`. Keep the migration
values file in the command:

```shell
cd your_cvat_helm_chart_directory

helm upgrade \
  --namespace "$CVAT_NAMESPACE" \
  "$CVAT_RELEASE" \
   . \
  -f your_cvat_helm_chart_values.yaml
```

Wait for the backend and frontend deployments to become ready. Check the
backend logs for Redis connection or authentication errors, then verify login
and run a small background operation such as an export.

Do not delete the local RDB dump until these checks have passed
and the normal backup policy has produced a new verified backup.
Old PVC is now used by the new Redis pod if you have chosen the PVC method. If not, you can delete it
after data was validated.

## Things to notice

1. Bitnami Redis uses a different user ID than CloudPirates Redis.
   It might cause issues and can be fixed with `volumePermissions.enabled: true`.
1. Bitnami Redis uses AOF, while CloudPirates Redis does not.
   AOF can be enabled using Helm values after the migration is complete.
1. Do not delete backups immediately after migration.

# Migrate PostgreSQL from Bitnami to CloudPirates

This procedure applies to CVAT installations deployed with the Helm chart. It
migrates the CVAT database from the Bitnami PostgreSQL chart to the
CloudPirates PostgreSQL chart by creating a logical dump and restoring it into
a new database on a separate persistent volume.

The migration requires downtime. Do not start it while imports, exports,
backups, or other background jobs are running.

## Before you begin

1. Make sure you have a current
   {{< ilink "/docs/administration/community/advanced/backup_guide#kubernetes" "backup of all CVAT data" >}}.
   Take the final database dump during maintenance as described below.
1. Keep the PostgreSQL major version unchanged during the chart migration. The
   example configuration migrates PostgreSQL 15 to PostgreSQL 15. Upgrade the
   database major version in a separate maintenance operation.
1. Check the source database size and ensure that the migration volume and the new
   PostgreSQL volume have enough free space. The supplied manifest requests 20 GiB.
   Increase it before applying the manifest when necessary.
1. Record every values file used by the current Helm release and its order. Use
   the same files in every `helm upgrade` command below, with
   `values-maintenance.yaml` last while maintenance mode is required.
1. The supplied migration manifest assumes that the Helm release is named
   `cvat`. If another release name is used, update `PGHOST` and the referenced
   secret name in `postgres-migration/pg-dump-pod.yaml` before applying it.

This guide uses the following environment variables:

```shell
export CVAT_NAMESPACE="cvat"
export CVAT_RELEASE="cvat"
export POSTGRES_STS="${CVAT_RELEASE}-postgresql"
export POSTGRES_POD="${POSTGRES_STS}-0"
export OLD_POSTGRES_PVC="data-${POSTGRES_STS}-0"
export MIGRATION_POD="postgres-migration-dump"
```

The StatefulSet, pod, and PVC names above are the defaults for the CVAT chart.
Confirm them before continuing:

```shell
kubectl get statefulset,pod,pvc --namespace "$CVAT_NAMESPACE"
```

## Put CVAT into maintenance mode

Before changing `Chart.yaml` or the PostgreSQL values,
{{< ilink "/docs/administration/community/advanced/backup_guide#put-cvat-into-maintenance-mode"
  "put CVAT into maintenance mode" >}}
with the Bitnami PostgreSQL chart still configured. Keep PostgreSQL running.

## Create and verify the database dump

{{< ilink "/docs/administration/community/advanced/backup_guide#back-up-postgresql"
  "Create and verify the PostgreSQL dump" >}}.
Keep the migration pod running and return here after copying the dump locally.

## Protect the old PostgreSQL volume

Check the StatefulSet PVC retention policy. An empty result means that the
Kubernetes default, `Retain`, applies:

```shell
kubectl get statefulset \
  --namespace "$CVAT_NAMESPACE" \
  "$POSTGRES_STS" \
  -o jsonpath='{.spec.persistentVolumeClaimRetentionPolicy}{"\n"}'
```

If either `whenDeleted` or `whenScaled` is `Delete`, change both values to
`Retain` before deleting the StatefulSet:

```shell
kubectl patch statefulset \
  --namespace "$CVAT_NAMESPACE" \
  "$POSTGRES_STS" \
  --type merge \
  -p '{"spec":{"persistentVolumeClaimRetentionPolicy":{"whenDeleted":"Retain","whenScaled":"Retain"}}}'
```

Find the persistent volume (PV) bound to the old PVC and check its reclaim
policy:

```shell
OLD_POSTGRES_PV=$(kubectl get pvc \
  --namespace "$CVAT_NAMESPACE" \
  "$OLD_POSTGRES_PVC" \
  -o jsonpath='{.spec.volumeName}')

kubectl get pv "$OLD_POSTGRES_PV" \
  -o jsonpath='{.spec.persistentVolumeReclaimPolicy}{"\n"}'
```

If the reclaim policy is `Delete`, change it to `Retain`:

```shell
kubectl patch pv "$OLD_POSTGRES_PV" \
  --type merge \
  -p '{"spec":{"persistentVolumeReclaimPolicy":"Retain"}}'
```

The StatefulSet retention policy protects the PVC when the StatefulSet is
deleted. The PV reclaim policy protects the underlying storage if the PVC is
deleted later. These are separate safeguards, and both must be checked.

## Prepare the CloudPirates chart

In the target CVAT version, `Chart.yaml` must refer to the CloudPirates chart
using the `postgresql` alias:

```yaml
- name: postgres
  version: "0.20.5"
  repository: https://cloudpirates-io.github.io/helm-charts
  condition: postgresql.enabled
  alias: postgresql
```

Update the chart dependencies and check the result:

```shell
helm dependency update
helm dependency list
```

The dependency list must contain a `postgres` entry for the CloudPirates
repository with an `ok` status.

Replace the Bitnami-specific `postgresql` values with the CloudPirates values.
The important settings for the standard CVAT chart are:

```yaml
postgresql:
  enabled: true

  image:
    registry: docker.io
    repository: postgres
    tag: "15.19@sha256:9b1d34adbce1dd07ee6e94b4a2cf698884b89bd44a6c9c12f5da8f3acbfe4957"
    imagePullPolicy: IfNotPresent

  auth:
    username: postgres
    database: postgres
    existingSecret: "{{ .Release.Name }}-postgres-secret"
    secretKeys:
      adminPasswordKey: postgres-password

  customUser:
    name: cvat
    database: cvat
    existingSecret: "{{ .Release.Name }}-postgres-secret"
    secretKeys:
      name: username
      database: database
      password: password

  service:
    port: 5432
    targetPort: 5432

  persistence:
    enabled: true
    volumeName: data-cloudpirates
    size: 8Gi

  secret:
    create: true
    name: "{{ .Release.Name }}-postgres-secret"
    password: cvat_postgresql
    postgres_password: cvat_postgresql_postgres
    replication_password: cvat_postgresql_replica
```

Set `persistence.size` and, when required, `persistence.storageClass` for the
target cluster. `volumeName: data-cloudpirates` is intentional: it makes the
new StatefulSet create a new PVC instead of mounting the Bitnami data volume.
Do not reuse the old PVC because the charts use different data directory
layouts and container user IDs.

Keep the existing database passwords or existing secret during this migration.
Do not combine the chart migration with credential rotation or a PostgreSQL
major-version upgrade. Also translate any custom resources, scheduling,
security context, PostgreSQL configuration, and storage settings from the old
chart to their CloudPirates equivalents.

## Install CloudPirates PostgreSQL

Delete the old StatefulSet, then immediately confirm that its PVC still exists:

```shell
kubectl delete statefulset \
  --namespace "$CVAT_NAMESPACE" \
  "$POSTGRES_STS"

kubectl wait \
  --namespace "$CVAT_NAMESPACE" \
  --for=delete \
  "pod/$POSTGRES_POD" \
  --timeout=5m

kubectl get pvc \
  --namespace "$CVAT_NAMESPACE" \
  "$OLD_POSTGRES_PVC"
```

Do not continue if the old PVC is missing. Install the new chart while keeping
CVAT in maintenance mode:

```shell
helm upgrade \
  --namespace "$CVAT_NAMESPACE" \
  "$CVAT_RELEASE" \
  . \
  -f your-cvat-values.yaml \
  -f values-maintenance.yaml
```

Wait for the new PostgreSQL StatefulSet to become ready:

```shell
kubectl rollout status \
  --namespace "$CVAT_NAMESPACE" \
  "statefulset/$POSTGRES_STS" \
  --timeout=10m
```

Confirm that the new PostgreSQL pod uses a new PVC and that the old PVC is
still present. With the values above, the new PVC is named
`data-cloudpirates-<release>-postgresql-0`:

```shell
kubectl get pod,pvc --namespace "$CVAT_NAMESPACE"
```

## Restore and verify the database

The migration pod now connects to the new PostgreSQL service.
{{< ilink "/docs/administration/community/advanced/backup_guide#restore-postgresql"
  "Restore and verify the database" >}}
before restarting CVAT.

## Bring CVAT back online

Run the upgrade again without `values-maintenance.yaml`. Keep every other
values file and its order unchanged:

```shell
helm upgrade \
  --namespace "$CVAT_NAMESPACE" \
  "$CVAT_RELEASE" \
  . \
  -f your-cvat-values.yaml
```

Wait for all CVAT workloads to become ready. Check the backend and worker logs
for database connection or migration errors, then verify login and perform a
small read/write operation such as creating a task and an export.

Keep the local dump, the migration PVC, and the old Bitnami PostgreSQL PVC and
PV until all checks have passed and the normal backup policy has produced a new
verified backup. The retained old volume is also the rollback path: if the
restore or verification fails, keep CVAT in maintenance mode, restore the
Bitnami dependency and values, delete the new PostgreSQL StatefulSet, and run
the Helm upgrade again so that Bitnami mounts the original volume using its existing PVC.

After the migration has been fully validated, the migration pod and PVC can be
removed:

```shell
kubectl delete \
  --namespace "$CVAT_NAMESPACE" \
  -f postgres-migration/pg-dump-pod.yaml
```

Deleting the old Bitnami PVC after its PV policy was changed to `Retain` leaves
the PV and underlying storage for manual cleanup; remove them only when the old
database and rollback path are no longer needed.

# Migrate ClickHouse from Bitnami to Altinity

This procedure applies to CVAT installations deployed with the Helm chart. It
migrates the analytics database from the Bitnami ClickHouse chart to the
[Altinity ClickHouse chart](https://github.com/Altinity/helm-charts) by creating
a logical dump and restoring it on a separate persistent volume.

The migration requires downtime. Do not start it while imports, exports, or
other background jobs are running. The procedure covers the standard CVAT
analytics deployment with one ClickHouse shard, one replica, no Keeper or
ZooKeeper, and the `cvat.events` table. Adapt and test it separately if the
source installation has additional databases, tables, replicas, or custom
ClickHouse configuration.

The Altinity chart and the Altinity ClickHouse Operator are licensed under
Apache-2.0.

## Before you begin

1. Make sure you have a current
   {{< ilink "/docs/administration/community/advanced/backup_guide#kubernetes" "backup of all CVAT data" >}}.
   Take the final database dump during maintenance as described below.
1. Confirm that the Kubernetes cluster is version 1.25 or later. Altinity
   ClickHouse Operator 0.27 requires Kubernetes 1.25 or later.
1. Keep the ClickHouse server version unchanged during the chart migration.
   The example below migrates CVAT ClickHouse 23.12.2 to the upstream
   `clickhouse/clickhouse-server:23.12.2.59` image. Upgrade ClickHouse in a
   separate maintenance operation.
1. Check the source database size and ensure that the migration volume and the new
   ClickHouse volume have enough free space. The supplied manifest requests 20 GiB.
   Increase it before applying the manifest when necessary.
1. Record every values file used by the current Helm release and its order. Use
   the same files in every `helm upgrade` command below. Append both maintenance
   values files, in the order shown, while maintenance mode is required.
1. The migration pod manifest is available at
   `cvat/helm-chart/clickhouse-migration/clickhouse-dump-pod.yaml`. It assumes
   that the Helm release is named `cvat` and that the analytics secret is named
   `cvat-analytics-secret`. If the deployment uses different names, update
   `CLICKHOUSE_SOURCE_HOST`, `CLICKHOUSE_TARGET_HOST`, and the referenced secret
   in that file before applying it.

This guide uses the following environment variables:

```shell
export CVAT_NAMESPACE="cvat"
export CVAT_RELEASE="cvat"
export CLICKHOUSE_STS="${CVAT_RELEASE}-clickhouse-shard0"
export CLICKHOUSE_POD="${CLICKHOUSE_STS}-0"
export OLD_CLICKHOUSE_PVC="data-${CLICKHOUSE_STS}-0"
export CLICKHOUSE_CHI="${CVAT_RELEASE}-clickhouse"
export CLICKHOUSE_TARGET_SERVICE="clickhouse-${CLICKHOUSE_CHI}"
export MIGRATION_POD="clickhouse-migration-dump"
```

The StatefulSet, pod, PVC, and ClickHouseInstallation names above are the
defaults for the CVAT chart. Confirm the source names before continuing:

```shell
kubectl version
kubectl get statefulset,pod,pvc,service --namespace "$CVAT_NAMESPACE"
```

## Put CVAT and Vector into maintenance mode

Before changing `Chart.yaml`, the ClickHouse values or the analytics secret,
keep the Bitnami ClickHouse chart configured and
{{< ilink "/docs/administration/community/advanced/backup_guide#put-cvat-into-maintenance-mode"
  "put CVAT into maintenance mode" >}}.
Then {{< ilink "/docs/administration/community/advanced/backup_guide#stop-vector"
  "drain and stop Vector" >}}. Keep ClickHouse running.

## Create and verify the ClickHouse dump

{{< ilink "/docs/administration/community/advanced/backup_guide#back-up-clickhouse"
  "Create and verify the ClickHouse dump" >}}.
When checking `source-version.txt`, confirm that the source version is `23.12.2.59`
for the target image in this guide. If it differs, stop and select the matching
upstream ClickHouse image. Keep the migration pod running and return here after
copying the dump locally.

## Protect the old ClickHouse volume

Check the StatefulSet PVC retention policy. An empty result means that the
Kubernetes default, `Retain`, applies:

```shell
kubectl get statefulset \
  --namespace "$CVAT_NAMESPACE" \
  "$CLICKHOUSE_STS" \
  -o jsonpath='{.spec.persistentVolumeClaimRetentionPolicy}{"\n"}'
```

If either `whenDeleted` or `whenScaled` is `Delete`, change both values to
`Retain` before replacing the Bitnami StatefulSet:

```shell
kubectl patch statefulset \
  --namespace "$CVAT_NAMESPACE" \
  "$CLICKHOUSE_STS" \
  --type merge \
  -p '{"spec":{"persistentVolumeClaimRetentionPolicy":{"whenDeleted":"Retain","whenScaled":"Retain"}}}'
```

Find the persistent volume (PV) bound to the old PVC and check its reclaim
policy:

```shell
OLD_CLICKHOUSE_PV=$(kubectl get pvc \
  --namespace "$CVAT_NAMESPACE" \
  "$OLD_CLICKHOUSE_PVC" \
  -o jsonpath='{.spec.volumeName}')

kubectl get pv "$OLD_CLICKHOUSE_PV" \
  -o jsonpath='{.spec.persistentVolumeReclaimPolicy}{"\n"}'
```

If the reclaim policy is `Delete`, change it to `Retain`:

```shell
kubectl patch pv "$OLD_CLICKHOUSE_PV" \
  --type merge \
  -p '{"spec":{"persistentVolumeReclaimPolicy":"Retain"}}'
```

The old PVC is not reused by Altinity. It is retained only as a rollback path.

## Prepare the Altinity charts

In the target CVAT version, replace the Bitnami ClickHouse dependency in
`Chart.yaml` with the Altinity ClickHouse chart:

```yaml
- name: clickhouse
  version: "0.3.13"
  repository: https://helm.altinity.com
  condition: clickhouse.enabled
```

The ClickHouse chart 0.3.13 includes Operator 0.27.2 as an optional dependency.
Disable that dependency in the values and add Operator 0.27.4 as a separate
top-level dependency:

```yaml
- name: altinity-clickhouse-operator
  alias: clickhouse-operator
  version: "0.27.4"
  repository: https://helm.altinity.com
  condition: clickhouse-operator.enabled
```

The alias is intentional. Use the same `clickhouse-operator` key for the
corresponding top-level values.

Update the chart dependencies and check the result:

```shell
helm dependency update
helm dependency list
```

The dependency list must contain the Altinity `clickhouse` and
`altinity-clickhouse-operator` charts with an `ok` status.

Set the application hostname to the service created by the Operator:

```yaml
analytics:
  clickhouseHost: "clickhouse-{{ .Release.Name }}-clickhouse"
```

Do not append `-service`. The Altinity chart uses a name ending in `-service`
for the internal CHI service template, not for the resulting Kubernetes
Service. By default, the Operator names the CHI-level Service
`clickhouse-{chi}`. For a release named `cvat`, the ClickHouseInstallation is
named `cvat-clickhouse`, so the target Service is
`clickhouse-cvat-clickhouse`.

Replace the Bitnami-specific ClickHouse values with the Altinity values:

```yaml
clickhouse:
  enabled: true

  # Operator 0.27.4 is installed as the separate dependency below.
  operator:
    enabled: false

  clickhouse:
    defaultUser:
      password_secret_name: cvat-analytics-secret
      allowExternalAccess: false
      hostIP: 127.0.0.1/32

    users:
      - name: user
        hostIP:
          - 0.0.0.0/0
        accessManagement: 1
        password_secret_name: cvat-analytics-secret

    shardsCount: 1
    replicasCount: 1

    image:
      repository: clickhouse/clickhouse-server
      tag: "23.12.2.59"
      pullPolicy: IfNotPresent

    persistence:
      enabled: true
      size: 1Gi
      accessMode: ReadWriteOnce
      storageClass: ""
      logs:
        enabled: false

  keeper:
    enabled: false

clickhouse-operator:
  enabled: true
```

Set `persistence.size` and, when required, `persistence.storageClass` for the
target cluster. These values create a new PVC; do not configure the old
Bitnami claim as an existing claim.

The `defaultUser` block configures the built-in ClickHouse `default` user and
restricts it to localhost. The `users` block explicitly recreates the `user`
account previously configured through Bitnami `auth.username`. It uses the
same password as the existing CVAT deployment. Credential rotation and
permission hardening should be performed separately after the migration.

## Extend the analytics secret

The Altinity chart expects the referenced password secret to contain a key
named `password`. Add that key to
`templates/analytics/cvat-analytics-secret.yml` while retaining the existing
uppercase keys used by CVAT, Vector, and Grafana:

```yaml
stringData:
  CLICKHOUSE_DB: {{ .Values.analytics.clickhouseDb }}
  CLICKHOUSE_USER: {{ .Values.analytics.clickhouseUser }}
  CLICKHOUSE_PASSWORD: {{ .Values.analytics.clickhousePassword }}
  CLICKHOUSE_HOST: {{ tpl (.Values.analytics.clickhouseHost) . }}
  CLICKHOUSE_PORT: {{ .Values.analytics.clickhousePort | quote }}
  password: {{ .Values.analytics.clickhousePassword | quote }}
```

Do not create a second application credentials secret. The standard analytics
secret is immutable, so it must be deleted immediately before the Helm upgrade
and recreated by Helm with the additional key. Do not delete it before the
dump has been verified.

## Install the Altinity CRDs

Install the Operator CRDs before the first Helm upgrade. The archives below
are downloaded by `helm dependency update`:

```shell
for crd in \
  CustomResourceDefinition-clickhouseinstallations.clickhouse.altinity.com.yaml \
  CustomResourceDefinition-clickhouseinstallationtemplates.clickhouse.altinity.com.yaml \
  CustomResourceDefinition-clickhousekeeperinstallations.clickhouse-keeper.altinity.com.yaml \
  CustomResourceDefinition-clickhouseoperatorconfigurations.clickhouse.altinity.com.yaml
do
  tar -xOzf ./charts/altinity-clickhouse-operator-0.27.4.tgz \
    "altinity-clickhouse-operator/crds/${crd}" \
    | kubectl apply --server-side -f -
done
```

Verify that all four CRDs are registered:

```shell
kubectl get crd | grep -E \
  'clickhouseinstallations|clickhouseinstallationtemplates|clickhousekeeperinstallations|clickhouseoperatorconfigurations'
```

## Install Altinity ClickHouse

Delete the immutable analytics secret:

```shell
kubectl delete secret \
  --namespace "$CVAT_NAMESPACE" \
  cvat-analytics-secret
```

The running migration pod retains the environment variables that it read from
the old secret. Install the new charts while keeping CVAT and Vector in
maintenance mode:

```shell
helm upgrade \
  --namespace "$CVAT_NAMESPACE" \
  "$CVAT_RELEASE" \
  . \
  -f your-cvat-values.yaml \
  -f values-maintenance.yaml \
  -f values-maintenance-analytics.yaml \
  --wait \
  --timeout 20m
```

Confirm that the Operator is ready, then watch the ClickHouseInstallation until
its status is `Completed`:

```shell
kubectl get crd | grep clickhouse
kubectl get deployment,pod --namespace "$CVAT_NAMESPACE"
kubectl get clickhouseinstallation \
  --namespace "$CVAT_NAMESPACE" \
  "$CLICKHOUSE_CHI" \
  --watch
```

After the installation has completed, verify the new service, pods, and PVCs:

```shell
kubectl get clickhouseinstallation,service,pod,pvc \
  --namespace "$CVAT_NAMESPACE"

kubectl get service \
  --namespace "$CVAT_NAMESPACE" \
  "$CLICKHOUSE_TARGET_SERVICE"

kubectl get pvc \
  --namespace "$CVAT_NAMESPACE" \
  "$OLD_CLICKHOUSE_PVC"
```

Do not continue if the new service is not ready or if the old Bitnami PVC is
missing.

## Restore and verify the ClickHouse data

{{< ilink "/docs/administration/community/advanced/backup_guide#restore-clickhouse"
  "Restore and verify the ClickHouse data" >}}
before bringing CVAT and Vector back online.

## Bring CVAT back online

Run the upgrade again without either maintenance values file. Keep every other
values file and its order unchanged:

```shell
helm upgrade \
  --namespace "$CVAT_NAMESPACE" \
  "$CVAT_RELEASE" \
  . \
  -f your-cvat-values.yaml \
  --wait \
  --timeout 20m
```

The CVAT ClickHouse initializer is idempotent. It was disabled during the
restore by `values-maintenance.yaml`; after maintenance mode is removed, it
checks the restored schema and applies only any missing CVAT migrations.

Wait for all CVAT workloads and Vector to become ready. Check the backend,
initializer, Vector, ClickHouse, and Operator logs for errors. Verify login,
perform a small read/write operation such as creating a task and an export,
then confirm that new analytics events appear in `cvat.events`.

Keep the local dump, the migration PVC, and the old Bitnami ClickHouse PVC and
PV until all checks have passed and the normal backup policy has produced a
new verified backup. The retained old volume is the rollback path; do not
delete it merely because the new ClickHouse pod is ready.

After the migration has been fully validated, the migration pod and PVC can be
removed:

```shell
kubectl delete \
  --namespace "$CVAT_NAMESPACE" \
  -f clickhouse-migration/clickhouse-dump-pod.yaml
```

Deleting the old Bitnami PVC after its PV policy was changed to `Retain` leaves
the PV and underlying storage for manual cleanup. Remove the old PVC, PV, and
local dump only when the migration and rollback window are complete.
