# CVAT Pytest Runtime Infrastructure Design

This package owns the pytest runtime used by the Python REST API, SDK, and CLI
tests. Its job is to make a CVAT instance available, restore known test state,
provide fixture-level restore operations, and collect diagnostics.

Docker Compose and Kubernetes implement the same fixture and lifecycle interface.

## Using the runtime from another test suite

Register `infra.plugin` in the suite's `pytest_plugins` alongside the fixture
modules it needs. In `pytest_configure`, set `config.stash[INSTANCE_CONFIG]`
to an `InstanceConfig` from `infra.instances`. The runtime reads it after
collection or when a lifecycle command starts. Without an override the plugin
uses this repository's paths and settings.

A suite can supply a `KubeDeployment` to select the namespace, release,
Minikube arguments, chart installer and extra HTTP services. The installer
receives a private cluster, a scoped kubectl client, the CVAT root and the
selected profile. It must deploy the services before returning. Pytest still
owns forwarding, seeding, diagnostics and teardown. Use a distinct run prefix
for each suite.

## Current Concepts

`RuntimeMode`

: Normalized lifecycle request: `auto`, `up`, `down`, `build`, and `dumpdb`.
  The public CLI supports both `--infra=<mode>` and short positional
  lifecycle commands.

`RuntimeRequest`

: Immutable parsed request from pytest options and environment-sensitive
  compatibility rules. Runtime code should use this normalized state instead of
  checking raw pytest options repeatedly.

`RuntimeConfig`

: Process-level configuration facade: pytest option registration, default
  values, repository paths, run-prefix validation, request parsing, and helpers
  for backend runtime state.

`RuntimeContext`

: Per-pytest-process runtime context: run id, run artifact directory, runtime
  root, and server URL helpers. It also writes `run-context.json` for a named
  runtime. Parallel workers keep their plans and failure logs in subdirectories
  of the controller run directory.

`RuntimeStateStore`

: Filesystem state store keyed by `--run-prefix`. It owns the runtime directory,
  `state.json`, and `run-context.json`. It does not know how Docker Compose or
  kube starts CVAT.

`LocalRuntimeConfig`

: Local Docker-backed runtime configuration for one named runtime. It owns the
  Docker Compose project identity, generated compose file paths, host-port state,
  and prefixed container names.

`InstanceConfig`

: Constructor dependency wiring for an `InfraInstance`, such as repository root,
  restore asset directory, readiness timeout, and optional compose overrides.

`InfraInstance`

: Fixture-facing backend interface. Fixtures call it to restore DB/data/Redis/
  ClickHouse state and execute commands inside CVAT/Redis without knowing the
  backend implementation.

`InfraPytestPlugin`

: Backend pytest hook surface for option registration and pytest lifecycle
  phases. The local plugin configures Compose discovery and the Kubernetes
  plugin registers Minikube resource options.

`LocalInstance`

: Current Docker Compose implementation of `InfraInstance`. It delegates local
  implementation details to `infra.instances.local`: Docker discovery, compose
  file generation, environment setup, stack compatibility, lifecycle orchestration,
  and cleanup.

## Service profiles

`pytest_runtestloop` resolves the profile from the final selection.
It validates each selected item's `infra_profile` markers, including inherited
and parameter marks. The strongest requirement wins, with `simple` as the
minimum. An insufficient explicit override is a usage error. Collection-only
runs report the choice without starting infrastructure. Empty selections start no
services. Lifecycle commands run at session start and default to `full`.

`RuntimeRequest.profile` holds the resolved choice. A larger running project
can satisfy automatic selection. An explicit override requires an exact
match. [profiles.py](instances/local/profiles.py) lists the
long-running Compose services. [Queue definitions](instances/profiles.py)
identify disabled queues for both runtimes.
The generated base Compose file puts omitted services behind an inactive
Compose profile. This keeps shared test overlays from adding them back.
The runtime includes the Moto overlay only for `standard` and `full`, and
the webhook receiver only for `full`. The Moto overlay disables EC2 metadata
lookups so anonymous S3 clients do not wait for instance credentials.
The reduced profiles disable analytics
and Vector event forwarding and omit the ClickHouse reset. The simple
profile has no host Moto endpoint.

Each managed container carries an `ai.cvat.pytest.profile` label. Discovery
checks labels on running and stopped containers so a compatible stopped
project can restart. Only running services supply endpoints. Discovery
rejects inconsistent labels. Teardown uses the full model so it can remove any
profile with the given project name after checking ownership.

Run `pytest tests/python/infra --infra-profile=simple --run-prefix=check-simple`
to check a disposable stack. Repeat with `standard` and `full` and separate
prefixes to check the other profiles.

## State restoration

The existing class and function fixtures delegate to one `LocalRestorer` per
local pytest session. It reads published ports from running containers with
the selected project's Compose and pytest labels. Restore fixtures require
these services even with `--no-services`. They never take a destructive
connection target from a saved state file. Pytest closes the clients before
automatic stack cleanup. Kubernetes supplies live tunnel ports and chart
credentials to the same [restore code](instances/restore.py).

### PostgreSQL

The maintenance connection uses the `postgres` database in autocommit mode.
It pins both the host and the connection address to loopback so an inherited
`PGHOSTADDR` cannot redirect destructive operations to another server.
After the fixture load, the runtime disconnects source sessions and copies
`cvat` to `test_db` with new connections to the template disabled. Before a
fixture replaces `cvat`, it disables connections to `test_db` again and
disconnects any sessions left on an older template. A missing template fails
before the working database is dropped. A connection probe lets the next
restore reconnect after a service restart. A partially executed restore is
never retried automatically.

### Background work and Redis

The runtime waits up to ten seconds for busy RQ workers, queued jobs,
jobs in transit and started jobs before replacing PostgreSQL or clearing
in-memory Redis. The check includes jobs marked queued after a multi-queue
worker has popped them. Expired started registrations are discarded only
after checking worker activity. If work remains, the error identifies a
blocking Redis key.

Some API calls enqueue incidental work even when the corresponding worker
is absent. For example, an organization change can enqueue a webhook.
During a reset, reduced profiles discard jobs still pending on disabled
queues and their nonperiodic job records. The check for active workers,
in-flight jobs and enabled queues runs before any deletion. A stopped
worker on an enabled queue does not make that queue safe to discard.

The reset waits for the `rq-scheduler` enqueue lock to clear and for RQ's
built-in scheduler to enqueue due retries. RQ keeps due entries registered
until its enqueue transaction completes. The check assumes the scheduler
and Redis share the Compose host clock. Future retries and deferred
dependencies are removed. The periodic job
IDs come from the sets maintained by CVAT's `syncperiodicjobs` command.

[reset_rq.lua](instances/reset_rq.lua) runs the check and queue cleanup
in one Redis operation. A full in-memory reset keeps periodic job records and
their schedule, worker registrations, scheduler locks and migration metadata.
It also clears the separate cache database. Kvrocks has its own reset fixture.
The script enumerates keys and blocks other Redis commands during the sweep.
Use a dedicated test stack with one pytest session per prefix. A new writer
can create keys after the script returns.

Run `pytest tests/python/infra/test_restore.py --run-prefix=restore-check`
to exercise these paths on a disposable project. The tests change database
connections and queue contents and skip the Kubernetes adapter.

## Kubernetes runtime

[Cluster](instances/kube/minikube.py) locks a directory under
`~/.local/state/cvat-pytest/kube/<prefix>` for the session. The private
kubeconfig and state file identify one randomly named Minikube profile.
The runtime checks the live CPU and memory configuration before reusing it.
A successful seed records the applied Django migrations and marks the cluster
ready for attachment. Reuse compares this record with the live database after
startup, before any fixture can restore an older schema. Normal seeding resets
the dedicated Moto server before loading objects on standard and full.

[Deployment](instances/kube/helm.py) copies the CVAT chart into a temporary
directory, loads local images and installs releases into the `internal`
namespace. Image IDs in pod annotations trigger updates for rebuilt tags.
The [test chart](../../k8s/test-chart) provides Moto on standard and full
profiles and the webhook receiver on full. The service name and namespace
match the seeded `webhooks.internal` URLs. The full profile consolidates
data and report queues into the utility worker.

[Kubectl](instances/kube/kubectl.py) selects ready pods and ignores terminating
ones. [Port forwarding](instances/kube/port_forward.py) binds ephemeral
loopback ports for Traefik, Moto when enabled, PostgreSQL, Redis and Kvrocks.
Database fixtures check the tunnel processes before reuse. Replacing a tunnel
refreshes the database clients without replaying an interrupted restore.
Before each test, pytest restarts exited HTTP service forwards on their
original local ports so existing clients keep their URLs.

A container restart can erase the extracted data template while the pod name
stays the same. Each restore checks for a completed extraction and nonempty
template in the same command that clears the data volume. If missing, pytest
copies and extracts the archive again on the selected pod before restoring.

## Expected Flows

Single local run:

1. pytest options are parsed into `RuntimeRequest`.
2. `RuntimeContext` creates the run id and artifact directory.
3. After filtering, `LocalPytestPlugin` checks for a compatible project.
   Tests and fixtures read endpoints from `shared.utils.config` at execution time.
4. `LocalInstance` writes the runtime context. The default project is `test`.
   Named projects use `cvat-pytest-<prefix>` and leave the default host ports free.
   Before startup or teardown, pytest checks Compose project and pytest ownership
   labels on containers (including stopped ones), volumes and networks. It also
   rejects unlabelled resources that would collide with generated names.
   Managed sessions run `docker compose up -d` to apply image and configuration
   changes before restoring test data. Docker assigns the published ports of
   fresh named projects at container startup. The runtime discovers actual
   endpoints after Compose starts and saves them for inspection. The default
   project keeps its fixed bindings.
5. In auto mode, pytest registers cleanup before it starts a new project.
   A project with existing containers or volumes stays available after the run.
   Compose can restart missing services without discarding those volumes.

With `--no-services`, pytest skips startup, seeding, and teardown. It discovers
named endpoints from running test containers and exits if discovery fails.
For the default project without saved state, pytest checks Docker first.
If no project is found or Docker is unavailable, automatic or explicit
full selection can use externally supplied endpoints.
With `--keep-data`, pytest still manages the services and waits for readiness.
Both modes allow per-test restores.
CI checks the `simple` profile on a disposable stack before starting
`standard` for the task data job. It verifies the standard stack from a
fresh temporary directory. The remaining tests run on `full`.
Each job runs `up` once, runs integrity checks with coverage collection deferred,
runs the selected tests against the same stack, and calls `down` after reporting.

Kubernetes runs use the same selection rules. A new automatic cluster is
removed after clients and tunnels close. A successful `up` preserves it for
later runs. Repeating `down` clears stale state even if the profile was
already deleted. On failure, pytest saves pod status, events and container
output under `kube-logs` in the run directory before teardown.

## Parallel local execution

[parallel.py](parallel.py) supplies a scheduler for local pytest-xdist
workers. The controller never acquires a fixture-facing CVAT instance.

1. Each worker collects the selection. Worker zero saves profile requirements
   in collection order. The scheduler checks identical test IDs before
   constructing one plan. Collection errors prevent dispatch by default.
2. The controller estimates costs from the `cvat/durations` pytest cache,
   including fixture setup and teardown. Without timings, simple cases get
   weight 0.1 and worker-dependent cases get weight 1. These are scheduling
   heuristics. Successful serial and parallel sessions update the cache.
3. Starting with full, the scheduler allocates workers in proportion to
   cumulative estimated work. It assigns the longest remaining case to the
   least loaded compatible worker. Simpler cases can fill spare capacity.
   Each worker receives one batch in original collection order. Fixed
   assignments prevent a worker from receiving a test its stack cannot run.
4. Before sending indices, the controller writes each worker's plan and
   registers fallback cleanup. The first test starts the worker's project
   outside the test timeout. Idle workers start no services. Workers use
   the same runtime fixtures, restoration and ownership checks as a serial run.
5. xdist forwards test reports to the controller. JUnit and pytest-cov use
   their distributed reporting support. Allure results share the requested
   directory. For container coverage, workers copy combined data for each
   enabled service into their own directories. The controller maps container
   source paths to the checkout and combines the data into one JSON report.
6. Worker process restarts are disabled. A worker crash fails the run. Its
   queued tests could require services absent on other workers. On normal
   exit workers clean up their projects. The controller checks for remaining
   owned projects on shutdown, including after interruption.

Kubernetes workers start independent Minikube profiles. Each records its worker
directory in the cluster state before starting Minikube. The controller takes
the prefix lock and checks this ownership record before collecting diagnostics
and deleting a cluster left by a crashed worker.
