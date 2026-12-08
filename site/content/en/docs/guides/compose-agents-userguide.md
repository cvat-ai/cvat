---
title: 'Docker Compose agent guide'
linkTitle: 'Docker Compose agent guide'
weight: 2
aliases:
  - /docs/guides/docker-compose-agent/
---

## Introduction

Since CVAT agents were announced, we have been working on making it easier for users to deploy their agents in CVAT
and we are excited to share with you new ways to do that. In this guide we will cover how to deploy your agent to CVAT
using Docker Compose.
This approach is not the only way to deploy your agent (see [Helm deployment guide](/docs/guides/helm-agents-userguide/)),
but it is a great option for those, who are not familiar with Kubernetes and want to quickly get
started with deploying their agents in CVAT.

In this guide we will cover the following topics:

- High-level overview of the Docker Compose approach for deploying CVAT agents
- How to prepare your machine for running CVAT agents with Docker Compose
- How to configure Docker Compose to run your CVAT agent
- How to run CVAT agent with Docker Compose
- How to clean up after running CVAT agent with Docker Compose
- Troubleshooting common issues with Docker Compose deployment

## High-level overview of the Docker Compose approach for deploying CVAT agents

In general the Docker Compose workflow consists of the following steps:

1. Register your model as a function in CVAT using [`cvat-cli`](/docs/api_sdk/cli/_index.md)
2. Run your agent that will be polling CVAT for new tasks and processing them with your model.
3. When agent is not needed anymore, deregister function in CVAT to clean up.


## How to prepare your machine for running CVAT agents with Docker Compose

To run CVAT agents with Docker Compose, you need to have the following software installed on your machine:

- [Docker](https://docs.docker.com/engine/install/)
- [Docker Compose](https://docs.docker.com/compose/install/)

Please refer to the official documentation for instructions on how to install Docker and Docker Compose on your machine.

Also, it has to be mentioned that your machine should have network access to the CVAT instance
where you want to deploy your agent, and you should have an API key for authentication in [CVAT](https://app.cvat.ai/profile#security).

## How to configure Docker Compose to run your CVAT agent

Clone the [CVAT model zoo](https://github.com/cvat-ai/cvat-models) and open the SAM2 tracker agent directory.

```bash
git clone https://github.com/cvat-ai/cvat-models.git
cd cvat-models/tracker/sam2/agent
```

In this folder you will find all necessary files to either build your own images based on the provided Dockerfile or
to use already build images that are available on our [Dockerhub](https://hub.docker.com/r/cvat/sam2_agent/tags).


### Environment configuration

To configure Docker Compose you need to provide the following information in the `.env` file:

CVAT_BASE_URL - URL of the CVAT instance where you want to deploy your agent. Defaults to <https://app.cvat.ai>

CVAT_ACCESS_TOKEN - Access token to use with cvat-cli to connect to CVAT instance. You can get it in CVAT UI: <https://app.cvat.ai/profile#security>

FUNCTION_NAME - Name of the function to register in CVAT. For example it could be SAM2 or MY_GREAT_MODEL.

IMAGE_URL - URL of the image to use for your agent. You can either build your own image or just
use the one from our repo: <https://hub.docker.com/r/cvat/>

AGENTS_COUNT - Number of agent replicas to run. Depends on the model.

ORG_SLUG - Your org slug. This is important if you want to share your function across the organization.

COMPOSE_PROFILES - whether to use cpu or gpu to run your agent. To use GPU, set this to "gpu".
Requires Linux + NVIDIA GPU + NVIDIA driver + NVIDIA Container Toolkit + GPU docker image

MODEL_CONFIG_PARAMS - Parameters to pass to the adapter function. Differs for each model.
Refer to the model documentation.
See `**/**/agent/.env` in the model zoo for another example.

### Video tasks (detectors only)

Detector agents (YOLO, RF-DETR, Hugging Face Transformers) need the
[OpenH264](https://github.com/cisco/openh264) library to annotate tasks created from video.
The agent images don't include it. There are two ways to provide it.

**Download at start.** This is the default. In `.env`:

```bash
INSTALL_OPENH264=true
```

When the agent container starts, it downloads Cisco's OpenH264 library
into a Docker volume, so later starts reuse it.
The container needs access to `https://ciscobinary.openh264.org`.
OpenH264 Video Codec provided by Cisco Systems, Inc.
The library is distributed under [Cisco's binary license](https://www.openh264.org/BINARY_LICENSE.txt).

To turn the download off, set `INSTALL_OPENH264=false`.

**Mount your own copy.**

1. Download an OpenH264 2.x library built for **Linux** and for the CPU architecture of the image.
2. In `.env`, set `OPENH264_LIBRARY_ABSOLUTE_PATH` to the absolute path of that file.
3. In `.env`, uncomment the line that adds the mount to the Compose files:

   ```bash
   COMPOSE_FILE=docker-compose.yaml:docker-compose-mount-openh264.yaml
   ```

   To combine it with another mount, list all the files, for example,
   `COMPOSE_FILE=docker-compose.yaml:docker-compose-mount-userdata.yaml:docker-compose-mount-openh264.yaml`.

With the mounted library, the agent doesn't download Cisco's library, even if `INSTALL_OPENH264=true`.

Image tasks work without the library. Interactors and trackers, such as SAM2, don't need it.

## How to run CVAT agent with Docker Compose

To run CVAT agent with Docker Compose, you need to run the following command in the terminal:

```bash
docker compose up
```

Now the image specified in the `.env` file will be pulled (if it is not already available locally):


![SAM2 agent image download](/images/sam2-agent-download-image.webp)

And then the container will be started:

![SAM2 agent compose console logs](/images/sam2-agent-compose-console-logs.webp)

So now you can go to CVAT UI and check that the model is registered:

![SAM2 agent model in UI](/images/sam2-agent-model-ui.webp)

Now lets test and track something to ensure that the agent is working properly.

So in this example I will do the following:

- Open my existing job
- Draw a new polygon
- Run annotation function

![Drawing a new polygon](/images/sam2-agent-polygon.webp)

![Running the AI tracker](/images/sam2-agent-ai-tracker.webp)

In console you will be able to see logs from the agent, that will indicate that the task is being processed:

![Agent processing task logs](/images/sam2-agent-processing-task-logs.webp)

After that you can move forward through frames and see that the polygon is being tracked:

![Tracking result on frames](/images/sam2-agent-result.webp)

## How to clean up after running CVAT agent with Docker Compose

Now, when you are done with testing your agent, you can stop it by pressing `CTRL + C` in the
terminal where you ran `docker compose up` command.
This will stop the container, but won't deregister the function from CVAT.

To deregister the function from CVAT, you should run the following command in the terminal:

```bash
docker compose run --rm cvat-function-deregister
```

![Deregistering the function](/images/sam2-agent-deregister.webp)

## Troubleshooting common issues with Docker Compose deployment

So most of the issues with Docker Compose deployment are related to the following:

- Incorrect configuration in the `.env` file. Please make sure that you have provided
correct CVAT_BASE_URL, CVAT_ACCESS_TOKEN, FUNCTION_NAME, IMAGE_URL and MODEL_CONFIG_PARAMS.
- In rare cases, there could be some issues with data on shared volume. You can check
that by running the following command in the terminal:

```bash
docker run --rm -v sam2_shared-data:/mnt alpine cat /mnt/FUNCTION_ID
```

Or you just can delete everything and start from scratch by running:

```bash
docker compose down -v
```

- Also there could be issues with MODEL_CONFIG_PARAMS. Please make sure that you have provided
  correct parameters for the model you are using.
  You can check the model documentation for more details on that.
- If a detector fails on video tasks, look for the error in the agent log:
  - "OpenH264 library not found" means `INSTALL_OPENH264` is not `true`
    and `docker-compose-mount-openh264.yaml` is not in `COMPOSE_FILE`.
  - "Could not download" at the agent start means the container cannot reach
    `https://ciscobinary.openh264.org`.
  - A loader message such as "invalid ELF header" or "wrong ELF class" means the library
    is not a Linux build for the image's CPU architecture.
- If `docker compose up` fails with "bind source path does not exist",
  check `OPENH264_LIBRARY_ABSOLUTE_PATH`. With Docker Desktop, the file must also be in a folder
  that Docker Desktop shares with containers (see **Settings → Resources → File sharing**).
