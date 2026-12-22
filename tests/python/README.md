<!--
 Copyright (C) 2021-2022 Intel Corporation

 SPDX-License-Identifier: MIT
-->

# Testing infrastructure for REST API v2.0

## Motivation

It was very annoying to support the testing infrastructure with FakeRedis,
unittest framework, hardcoded data in the code.
[DRF testing](https://www.django-rest-framework.org/api-guide/testing/)
approach works well only for a single server. But if you have a number
of microservices, it becomes really hard to implement reliable tests.
For example, CVAT consists of server itself, OPA, Redis, DB, Nuclio services.
Also it is worth to have a real instance with real data inside and tests
the server calling REST API directly (as it done by users).

## How to run?
**Initial steps**

1. On Debian/Ubuntu, make sure that your `$USER` is in `docker` group:
   ```shell
   sudo usermod -aG docker $USER
   ```
1. Follow [this guide](../../site/content/en/docs/api_sdk/sdk/developer-guide.md) to prepare
   `cvat-sdk` and `cvat-cli` source code
1. Install all necessary requirements before running REST API tests:
   ```shell
   pip install -r ./tests/python/requirements.txt
   ```
1. Stop any other CVAT containers which you run previously. They keep ports
which are used by containers for the testing system.

**Running tests**

- Run all REST API tests:

  ```shell
  pytest tests/python
  ```

  This command will automatically start all necessary docker containers.
  See the [contributing guide](../../site/content/en/docs/contributing/running-tests.md)
  to get more information about tests running.

**Service profiles**

For Compose and Kubernetes, pytest starts the smallest profile that meets the
requirements of all selected tests. It chooses once after applying filters
such as `-k` and `-m`. Use `--collect-only` to preview the minimum without
starting Docker. The entire suite and a standalone `up` use `full` by default.

| Profile | Services | Example selection |
| --- | --- | --- |
| `simple` | Server, PostgreSQL, Redis, Kvrocks, OPA and Traefik | `tests/python/rest_api/test_server.py` |
| `standard` | Simple plus Moto, bucket initialization, import, export and chunk workers | `tests/python/sdk/test_annotation_import.py` |
| `full` | All services including analytics, UI, webhook receiver and all workers | `tests/python` |

Compose runs one server process and one process per enabled worker in both reduced profiles.
Tests that need webhook delivery, report generation or consensus merging
require `full`.

```shell
pytest tests/python/rest_api/test_server.py
pytest tests/python -k test_task_data --collect-only
pytest tests/python up --infra-profile=standard --run-prefix=storage
pytest tests/python/sdk/test_annotation_import.py --run-prefix=storage --no-services
pytest tests/python down --run-prefix=storage
```

An existing larger stack can serve a smaller selection. To force a specific
stack, use `--infra-profile=simple`, `standard` or `full`. An explicit profile
must match any existing project and support every selected test. An
insufficient profile fails before tests run. To change profiles, choose
a new `--run-prefix` or run `down` first if you can discard the project's volumes.

### Kubernetes runs

Use a POSIX host with Docker, Minikube, kubectl and Helm on the search path.
Build the CVAT images with `pytest tests/python build` or set `CVAT_VERSION`
to the tag of your local `cvat/server` and `cvat/ui` images. Helm downloads
the chart dependencies during managed startup.

```shell
pytest tests/python --platform=kube --timeout=30
```

Pytest creates a dedicated Minikube profile with the Docker driver. By default
it requests four CPUs and 8192 MiB. Use `--kube-cpus` and `--kube-memory`
(in MiB) to change those values at creation. A conflicting request on reuse
fails before deployment. Use a separate prefix for each concurrent session.

A normal run removes the cluster it creates, including on failure. To reuse
a cluster between sessions, run the following commands from the repository root.

```shell
pytest tests/python up --platform=kube --run-prefix=review --infra-profile=standard
pytest tests/python/sdk/test_annotation_import.py --platform=kube --run-prefix=review --no-services
pytest tests/python down --platform=kube --run-prefix=review
```

`up` leaves the cluster running. Each pytest process opens its own loopback
ports and closes them on exit. `--no-services` attaches to the seeded cluster
without deploying or seeding it. `--keep-data` applies image and chart updates
and skips the initial reset. Test fixtures can still replace data in both modes.
Both modes check the live Django migration history against the seeded database
template. If the history differs or the cluster predates this check, run `up`
with the same prefix and profile to reseed, or use a new prefix to preserve
the existing data. Reseeding also clears Moto storage on standard and full.
`down` deletes the dedicated cluster and its volumes. To recover from a forced
termination, run `down` with the same prefix.

### Parallel Kubernetes runs

```shell
pytest tests/python --platform=kube --parallel=3 --collect-only -q
pytest tests/python --platform=kube --parallel=3 --kube-cpus=2 --kube-memory=4096 --timeout=30
```

Each active worker starts a separate Minikube cluster. CPU and memory options
apply to **each cluster**. Regular and nightly CI request two CPUs and 4 GiB
per cluster for three workers. The scheduler automatically selects the
smallest compatible profile for each worker. Use the collection preview to
see the assignments before starting clusters.

CI caches test durations from successful Kubernetes runs to balance later
assignments. A cold cache uses profile-based estimates. The
`kubernetes-resources` artifact records host CPU, available memory, disk
space, out-of-memory kills and pod restarts. On cgroup v2 hosts it also
samples CPU limits, usage, throttling, pressure and memory for each node.

Only fresh runs support parallelism. Omit lifecycle commands, `--keep-data`
and `--no-services`.

Each worker stores its plan, port-forward logs and failure diagnostics in
its own `gw*` directory under the run directory. If the controller is killed,
use the prefix in each `plan.json` with `pytest tests/python down --platform=kube
--run-prefix=<worker-prefix>`.

### Parallel local runs

```shell
pytest tests/python --parallel=2 --collect-only -q
pytest tests/python --parallel=2 --run-prefix=local
pytest tests/python -n 2 --cov --cov-report=json --alluredir=tests/python/allure-results
```

Start with two workers. Each active worker runs its own complete Compose
project, including a database and both Redis stores. Increase the count
only if the host has enough memory, CPU and disk throughput. A forced
`--infra-profile=full` starts the full service set on every active worker.

The preview shows each worker's profile and test count. The scheduler
learns test durations from successful local runs in pytest's cache.
It can split a class across projects, so its class fixtures may run more
than once. A shared class fixture must be able to initialize independently.

Use pytest-xdist's `-n N` spelling with `--cov` so pytest-cov sees the
worker count at startup. Both spellings use the same CVAT scheduler.
With a coverage-enabled server image and `COVERAGE_PROCESS_START=.coveragerc`,
the controller also writes `coverage_containers.json` across workers.

Parallel runs manage fresh local projects. Leave out `--no-services`,
`--keep-data`, `--rebuild`, lifecycle commands and Kubernetes options.
The run prefix is extended with a unique ID and worker name. The run
directory printed by pytest contains each worker's `plan.json` with its
project prefix, profile and test IDs. Failed workers save container logs
in the same worker directory. If the controller is killed before it can
clean up, use `pytest tests/python down --run-prefix=<worker-prefix>`
for each leftover project identified in the plans.

**Declaring test requirements**

Unmarked tests require only `simple`. Mark a function, class, parameter
or module with its minimum requirement. Pytest uses the strongest applicable
marker, so a method can raise the requirement of its class.

```python
@pytest.mark.infra_profile("standard")
class TestData:
    def test_import(self):
        ...

    @pytest.mark.infra_profile("full")
    def test_generate_quality_report(self):
        ...
```

Read `shared.utils.config.BASE_URL` at test or fixture execution time because
endpoints are assigned after collection.

**Compose lifecycle commands**

- `pytest tests/python build` rebuilds the CVAT server and UI development images.
- `pytest tests/python up` starts the managed test stack, restores test state, and exits.
- `pytest tests/python down` stops the managed test stack and removes its volumes.
- `pytest tests/python dumpdb` updates `tests/python/shared/assets/cvat_db/data.json`
  from a running managed test stack without restoring state first.

Local restore fixtures use the PostgreSQL and Redis clients from
`tests/python/requirements.txt`. Refresh these dependencies when upgrading.
Use a dedicated pytest-managed project for each concurrent run. Even with
`--no-services`, fixture resets require the project's published database and
Redis ports and can replace test data. See [local state restoration](infra/DESIGN.md#state-restoration).

## How to upgrade testing assets?

When you have a new use case which cannot be expressed using objects already
available in the system like comments, users, issues, please use the following
procedure to add them:

1. Run a clean CVAT instance and restore the test runtime state
   ```console
   pytest tests/python up
   ```
1. Add new objects (e.g. issues, comments, tasks, projects)
1. Backup DB and data volume using commands below
1. Don't forget to dump new objects into corresponding json files inside
   assets directory
1. Commit cvat_data.tar.bz2 and data.json into git. Be sure that they are
   small enough: ~300K together.

It is recommended to use dummy and tiny images. You can generate them using
Pillow library. See a sample code below:

```python
from PIL import Image
from PIL.ImageColor import colormap, getrgb
from random import randint


for i, color in enumerate(colormap):
    size = (randint(100, 1000), randint(100, 1000))
    img = Image.new('RGB', size, getrgb(color))
    img.save(f'{i}.png')
```

## How to backup DB and data volume?

To backup DB and data volume, please use commands below.

```console
pytest tests/python dumpdb
docker exec test_cvat_server_1 tar --exclude "/home/django/data/cache" -cjv /home/django/data > tests/python/shared/assets/cvat_db/cvat_data.tar.bz2
```

> Note: `dumpdb` uses `--indent 2`. If you dump `data.json` manually without
> this option or with another value, it can lead to merge problems.

## How to update *.json files in the assets directory?

If you have updated the test database and want to update the assets/*.json
files as well, run the appropriate script:

```
pytest tests/python up
python tests/python/shared/utils/dump_objects.py
```

## How to restore DB and data volume?

To restore DB and data volume, please use commands below.

```console
cat tests/python/shared/assets/cvat_db/data.json | docker exec -i test_cvat_server_1 python manage.py loaddata_sorted
cat tests/python/shared/assets/cvat_db/cvat_data.tar.bz2 | docker exec -i test_cvat_server_1 tar --strip 3 -C /home/django/data/ -xj
```

## Assets directory structure

Assets directory has two parts:

- `cvat_db` directory --- this directory contains all necessary files for
  successful restoring of test db
  - `cvat_data.tar.bz2` --- archive with data volumes;
  - `data.json` --- file required for DB restoring.
    Contains all information about test db;
  - `restore.sql` --- SQL script for creating copy of database and
  killing connection for `cvat` database.
  Script should be run with variable declaration:
  ```
  # create database <new> with template <existing>
  psql -U root -d postgres -v from=<existing> -v to=<new> restore.sql
  ```
- `*.json` files --- these file contains all necessary data for getting
  expected results from HTTP responses

## FAQ

1. How to merge two DB dumps?

   In common case it should be easy just to merge two JSON files.
   But in the case when a simple merge fails, you have to first merge
   the branches, then re-create the changes that you made.

1. How to upgrade cvat_data.tar.bz2 and data.json?

   After every commit which changes the layout of DB and data directory it is
   possible to break these files. But failed tests should be a clear indicator
   of that.

1. Should we use only json files to re-create all objects in the testing
   system?

   Construction of some objects can be complex and takes time (backup
   and restore should be much faster). Construction of objects in UI is more
   intuitive.

1. How we solve the problem of dependent tests?

   Since some tests change the database, these tests may be dependent on each
   other, so in current implementation we avoid such problem by restoring
   the database after each test function (see `conftest.py`)

1. Which user should be selected to create new resources in test DB?

   If for your test it's no matter what user should send a request,
   then better to choose `admin1` user for creating new resource.

## Troubleshooting

1. If your tests was failed due to date field incompatibility and you have
   error message like this:
   ```
   assert {'values_chan...34.908528Z'}}} == {}
   E                 Left contains 1 more item:
   E                 {'values_changed': {"root['results'][0]['updated_date']": {'new_value': '2022-03-05T08:52:34.908000Z',
   E                                                                            'old_value': '2022-03-05T08:52:34.908528Z'}}}
   E                 Use -v to get the full diff
   ```
   Just dump JSON assets with:
   ```
   python3 tests/python/shared/utils/dump_objects.py
   ```

1. If your test infrastructure has been corrupted and you have errors during db restoring.
   You should to create (or recreate) `cvat` database:
   ```
   docker exec test_cvat_db_1 dropdb --if-exists cvat
   docker exec test_cvat_db_1 createdb cvat
   docker exec test_cvat_server_1 python manage.py migrate
   ```

1. Perform migrate when some relation does not exists. Example of error message:
   ```
   django.db.utils.ProgrammingError: Problem installing fixture '/data.json': Could not load admin.LogEntry(pk=1): relation "django_admin_log" does not exist`
   ```
   Solution:
   ```
   docker exec test_cvat_server_1 python manage.py migrate
   ```

1. If for some reason you need to recreate cvat database, but using `dropdb`
   you have error message:
   ```
   ERROR:  database "cvat" is being accessed by other users
   DETAIL:  There are 1 other session(s) using the database.
   ```
   In this case you should terminate all existent connections for cvat database,
   you can perform it with command:
   ```
   docker exec test_cvat_db_1 psql -U root -d postgres -v from=cvat_server -v to=test_db -f restore.sql
   ```
