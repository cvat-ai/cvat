# CVAT Pytest Runtime Infrastructure Design

This package owns the pytest runtime used by the Python REST API, SDK, and CLI
tests. Its job is to make a CVAT instance available, restore known test state,
provide fixture-level restore operations, and collect diagnostics.

Docker Compose uses the local runtime. Kubernetes uses the existing
`kube_legacy` adapter and an externally deployed cluster.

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
  runtime. That file is intentionally present before parallel mode because child
  pytest processes will need to attach their artifacts to the parent run.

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
  phases. It is intentionally kept even though the current PR only has a local
  implementation; parallel mode needs collection and runtestloop hooks, and kube
  will need backend-specific option/configuration hooks.

`LocalInstance`

: Current Docker Compose implementation of `InfraInstance`. It delegates local
  implementation details to `infra.instances.local`: Docker discovery, compose
  file generation, environment setup, stack compatibility, lifecycle orchestration,
  and cleanup.

## Local profiles

`pytest_runtestloop` resolves the local profile from the final selection.
It validates each selected item's `infra_profile` markers, including inherited
and parameter marks. The strongest requirement wins, with `simple` as the
minimum. An insufficient explicit override is a usage error. Collection-only
runs report the choice without Docker discovery. Empty selections start no
services. Lifecycle commands run at session start and default to `full`.

`RuntimeRequest.profile` holds the resolved choice. A larger running project
can satisfy automatic selection. An explicit override requires an exact
match. [profiles.py](instances/local/profiles.py) lists the
long-running services and queues without workers for each local profile.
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

## Local state restoration

The existing class and function fixtures delegate to one `LocalRestorer` per
local pytest session. It reads published ports from running containers with
the selected project's Compose and pytest labels. Restore fixtures require
these services even with `--no-services`. They never take a destructive
connection target from a saved state file. Pytest closes the clients before
automatic stack cleanup. Kubernetes continues to use its pod commands.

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

The local runtime waits up to ten seconds for busy RQ workers, queued jobs,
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

[reset_rq.lua](instances/local/reset_rq.lua) runs the check and queue cleanup
in one Redis operation. A full in-memory reset keeps periodic job records and
their schedule, worker registrations, scheduler locks and migration metadata.
It also clears the separate cache database. Kvrocks has its own reset fixture.
The script enumerates keys and blocks other Redis commands during the sweep.
Use a dedicated test stack with one pytest session per prefix. A new writer
can create keys after the script returns.

Run `pytest tests/python/infra/test_restore.py --run-prefix=restore-check`
to exercise these paths on a disposable project. The tests change database
connections and queue contents and skip the Kubernetes adapter.

## Target Concepts

These concepts are not fully implemented in this PR, but the current naming and
hook points are kept to make the next kube/parallel PRs straightforward.

`KubeRuntimeConfig` (TBD)

: Kube-backed runtime state for one named runtime: namespace/release/profile
  identity, base URL or port-forward state, persisted compatibility metadata,
  and any state needed to attach to a kube runtime.

`KubeInstance` (TBD)

: Kubernetes implementation of `InfraInstance`. It should manage minikube, Helm,
  port forwards, restore helpers, and diagnostics behind the same fixture-facing
  interface as `LocalInstance`.

`ParallelInstance` (TBD)

: Parent-process orchestration instance. It does not provide a CVAT target to
  fixtures; it plans lanes, launches child pytest processes, streams events, and
  handles parent-level lifecycle commands.

`ParallelLane` (TBD)

: One concrete child runtime: lane index, profile, run-prefix/project name,
  artifact directory, backend-specific arguments, and persisted backend state.

`ParallelPlatformAdapter` (TBD)

: Backend-specific lane materialization. Local lanes allocate Compose projects
  and host ports; kube lanes will choose kube namespace/release/port-forward
  state explicitly.

## Expected Flows

Single local run:

1. pytest options are parsed into `RuntimeRequest`.
2. `RuntimeContext` creates the run id and artifact directory.
3. After collection and filtering, `LocalPytestPlugin` resolves local ports.
   Tests and fixtures read endpoints from `shared.utils.config` at execution time.
4. `LocalInstance` writes the runtime context. The default project is `test`.
   Named projects use `cvat-pytest-<prefix>` and leave the default host ports free.
   Before startup or teardown, pytest checks Compose project and pytest ownership
   labels on containers (including stopped ones), volumes and networks. It also
   rejects unlabelled resources that would collide with generated names.
   Managed sessions run `docker compose up -d` to apply image and configuration
   changes before restoring test data.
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

Current kube run:

1. The same `RuntimeRequest` and `RuntimeContext` are used.
2. `kube_legacy` handles the existing kube startup and fixture restore behavior.
3. Local-only lifecycle modes remain rejected for kube.

Future parallel run:

1. The parent process creates a plan and lane definitions.
2. A platform adapter persists lane state and writes `run-context.json` for each
   lane runtime.
3. Child pytest processes load the parent run context and create a normal backend
   `InfraInstance`.
4. The parent process coordinates and replays events; it does not expose fixture
   restore or exec capabilities.
