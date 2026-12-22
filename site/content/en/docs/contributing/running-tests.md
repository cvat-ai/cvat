---
title: 'Running tests'
linkTitle: 'Running tests'
weight: 11
description: 'Instructions on how to run all existence tests.'
---

# E2E tests

**Initial steps**:
1. Run CVAT instance:
   ```shell
   docker compose \
             -f docker-compose.yml \
             -f docker-compose.dev.yml \
             -f components/serverless/docker-compose.serverless.yml \
             -f tests/docker-compose.moto.yml \
             -f tests/docker-compose.file_share.yml up -d
   ```
1. Add test user in CVAT:
   ```shell
   docker exec -i cvat_server \
             /bin/bash -c \
             "echo \"from django.contrib.auth import get_user_model; get_user_model().objects.create_superuser('admin', 'admin@localhost.company', '12qwaszx')\" | python3 ~/manage.py shell"
   ```
1. Install npm dependencies:
   ```bash
   cd tests
   yarn --immutable
   ```

If you want to get a code coverage report, instrument the code:
```bash
yarn --immutable
yarn run coverage
```

**Running tests**

```bash
yarn run cypress:run:chrome
yarn run cypress:run:chrome:canvas3d
```

# REST API, SDK and CLI tests

**Initial steps**

1. Follow {{< ilink "/docs/api_sdk/sdk/developer-guide" "this guide" >}} to prepare
   `cvat-sdk` and `cvat-cli` source code
1. Install all necessary requirements before running REST API tests:
   ```bash
   pip install -e ./cvat-sdk -e ./cvat-cli -r ./tests/python/requirements.txt
   ```
1. Stop any other CVAT containers which you run previously. They keep ports
which are used by containers for the testing system.

**Running tests**

Run all REST API tests:

```bash
pytest tests/python
```

This command will automatically start all necessary docker containers.

To run the Python suite in Kubernetes, install Minikube, kubectl and Helm
on a POSIX host with Docker. Build the local images with `pytest tests/python build`,
then run `pytest tests/python --platform=kube --timeout=30`. Pytest creates
a dedicated Minikube cluster and removes it when the run finishes.
See the [test README](https://github.com/cvat-ai/cvat/blob/develop/tests/python/README.md#kubernetes-runs)
for cluster reuse and resource options.

Use these commands to manage the local test runtime:

| Command | Behavior |
| --- | --- |
| `pytest tests/python build` | Rebuild CVAT server and UI images and exit. |
| `pytest tests/python up` | Start test services, restore runtime state from test assets, and exit. |
| `pytest tests/python down` | Stop and remove test services and volumes. |
| `pytest tests/python dumpdb` | Update `tests/python/shared/assets/cvat_db/data.json` from a running stack and exit. |

The explicit `--infra=build`, `--infra=up`, `--infra=down`, and `--infra=dumpdb`
forms are equivalent to the short commands.

The default `pytest tests/python` command applies image and Compose changes, restores runtime
state from test assets, runs tests, and tears down services it started automatically.
Use `up` when you want to keep the stack running for repeated work and `down` when
you want to remove it.

Use the same `--run-prefix` for every command that targets a named stack. For example,
`pytest tests/python up --run-prefix=review` starts the Compose project `cvat-pytest-review`.
Named stacks leave the default stack's ports available. Pytest refuses to manage
resources without its ownership labels, including stacks created by older versions.
Use a fresh prefix if you encounter a conflict.
Run `pytest tests/python down --run-prefix=review` to remove it and its volumes.

- `--keep-data` skips the initial data reset. Use it with a previously seeded stack.
- `--no-services` leaves startup, seeding and shutdown to the caller. Per-test
  fixtures still restore data in the running test containers. For a named stack,
  pytest discovers the live ports from Docker and stops if they are unavailable.
- `--no-coverage-collection` skips copying coverage from containers at session end.
  This lets multiple pytest sessions share one coverage run.
- `--collect-only` lists tests without starting services.

Pytest prints the run directory in its session header. Failed local test runs save
container logs there before cleanup.

If you want to get a code coverage report, use special option for it:
```bash
COVERAGE_PROCESS_START=.coveragerc pytest tests/python build
COVERAGE_PROCESS_START=.coveragerc pytest tests/python --cov --cov-report xml
```

**Debugging**

Currently, this is only supported in deployments based on Docker Compose,
which should be enough to fix errors arising in REST API tests.

To debug a server deployed with Docker, you need to do the following:

- Adjust env variables in the `docker-compose.dev.yml` file for your test case

- Rebuild the images and start the test containers:

```bash
CVAT_DEBUG_ENABLED=yes pytest tests/python build
CVAT_DEBUG_ENABLED=yes pytest tests/python up
```

Now, you can use VS Code tasks to attach to the running server containers.
To attach to a container, run one of the following tasks:
- `REST API tests: Attach to server` for the server container
- `REST API tests: Attach to RQ low` for the low priority queue worker
- `REST API tests: Attach to RQ default` for the default priority queue worker

If you have a custom development environment setup, you need to adjust
host-remote path mappings in the `.vscode/launch.json`:
```json
...
"pathMappings": [
   {
      "localRoot": "${workspaceFolder}/my_venv",
      "remoteRoot": "/opt/venv",
   },
   {
      "localRoot": "/some/other/path",
      "remoteRoot": "/some/container/path",
   }
]
```

Extra options:
- If you want the server to wait for a debugger on startup,
  use the `CVAT_DEBUG_WAIT_CLIENT` environment variable:
  ```bash
  CVAT_DEBUG_WAIT_CLIENT=yes pytest ...
  ```
- If you want to change the default debugging ports, check the `*_DEBUG_PORT`
  variables in the `docker-compose.dev.yml`


# Server unit tests

**Initial steps**
1. If you run unit tests on Linux, ensure that `poppler-utils` and `unrar` are installed on your system:
   ```bash
   sudo apt-get update
   sudo apt-get install -y poppler-utils unrar
   ```
1. Install necessary Python dependencies:
   ```bash
   pip install -r cvat/requirements/testing.txt
   ```
1. Build CVAT server image
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.dev.yml build cvat_server
   ```
1. Run cvat_opa container
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d cvat_opa
   ```

**Running tests**
1. Python tests
   ```bash
   python manage.py test --settings cvat.settings.testing cvat/apps -v 2
   ```

If you want to get a code coverage report, run the next command:
   ```bash
   coverage run manage.py test --settings cvat.settings.testing cvat/apps -v 2
   ```

**Debugging**
1. Run `server: tests` debug task in VSCode
1. If you want to debug particular tests then change the configuration
of the corresponding task in `./vscode/launch.json`, for example:
   ```json
   {
       "name": "server: tests",
       "type": "python",
       "request": "launch",
       "justMyCode": false,
       "stopOnEntry": false,
       "python": "${command:python.interpreterPath}",
       "program": "${workspaceRoot}/manage.py",
       "args": [
           "test",
           "--settings",
           "cvat.settings.testing",
           "cvat/apps/engine",
           "-v", "2",
           "-k", "test_api_v2_projects_",
       ],
       "django": true,
       "cwd": "${workspaceFolder}",
       "env": {},
       "console": "internalConsole"
   }
   ```


<a id="opa-tests"></a>
## IAM and Open Policy Agent tests

### Generate tests

```bash
python cvat/apps/iam/rules/tests/generate_tests.py
```

### Run testing

- In a Docker container
```bash
docker compose run --rm -v "$PWD:/mnt/src:ro" -w /mnt/src \
    cvat_opa test -v cvat/apps/*/rules
```

- or execute OPA directly
```bash
curl -L -o opa https://openpolicyagent.org/downloads/v0.63.0/opa_linux_amd64_static
chmod +x ./opa
./opa test cvat/apps/*/rules
```

### Linting Rego

The Rego policies in this project are linted using [Regal](https://github.com/styrainc/regal).

- In a Docker container
```bash
docker run --rm -v ${PWD}:/mnt/src:ro -w /mnt/src \
    ghcr.io/styrainc/regal:0.11.0 \
    lint cvat/apps/*/rules
```

- or execute Regal directly
```bash
curl -L -o regal https://github.com/StyraInc/regal/releases/download/v0.11.0/regal_Linux_x86_64
chmod +x ./regal
./regal lint cvat/apps/*/rules
```
