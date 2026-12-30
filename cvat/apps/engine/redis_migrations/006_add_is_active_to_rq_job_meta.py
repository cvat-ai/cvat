# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from logging import Logger
from pathlib import Path

import django_rq
from django.conf import settings
from rq.job import Job

from cvat.apps.engine.log import get_migration_logger
from cvat.apps.engine.utils import take_by
from cvat.apps.iam.models import User
from cvat.apps.redis_handler.redis_migrations import BaseMigration


def _needs_migration(job: Job) -> bool:
    user_meta = job.meta.get("user")
    return isinstance(user_meta, dict) and "is_active" not in user_meta


def _migrate_jobs(jobs: list[Job], *, connection, logger: Logger) -> None:
    jobs_to_migrate = [job for job in jobs if _needs_migration(job)]
    if not jobs_to_migrate:
        return

    user_ids: set[int] = {job.meta["user"]["id"] for job in jobs_to_migrate}
    is_active_by_id: dict[int, bool] = dict(
        User.objects.filter(pk__in=user_ids).values_list("pk", "is_active")
    )

    with connection.pipeline() as pipeline:
        for job in jobs_to_migrate:
            user_id = job.meta["user"]["id"]
            is_active = is_active_by_id.get(user_id)

            if is_active is None:
                logger.warning(
                    "User %s referenced by job %s no longer exists, "
                    "backfilling is_active with False",
                    user_id,
                    job.id,
                )
                is_active = False

            logger.info("Backfilling is_active for job %s", job.id)
            job.meta["user"]["is_active"] = is_active

            meta = job.serializer.dumps(job.meta)
            pipeline.hset(job.key, "meta", meta)

        pipeline.execute()


class Migration(BaseMigration):
    def run(self) -> None:
        with get_migration_logger(Path(__file__).stem) as logger:
            for queue_name in settings.RQ_QUEUES:
                queue: django_rq.queues.DjangoRQ = django_rq.get_queue(
                    queue_name, connection=self.connection
                )

                for registry in (
                    queue,
                    queue.started_job_registry,
                    queue.deferred_job_registry,
                    queue.scheduled_job_registry,
                    queue.finished_job_registry,
                    queue.failed_job_registry,
                ):
                    job_ids = list(registry.get_job_ids())
                    for subset in take_by(job_ids, 1000):
                        jobs = list(queue.job_class.fetch_many(subset, connection=self.connection))
                        for idx, job in enumerate(jobs):
                            if job is None:
                                registry.remove(subset[idx])

                        _migrate_jobs(
                            [job for job in jobs if job is not None],
                            connection=self.connection,
                            logger=logger,
                        )

            scheduler = django_rq.get_scheduler(next(iter(settings.RQ_QUEUES)))
            scheduled_jobs = list(scheduler.get_jobs())
            for subset in take_by(scheduled_jobs, 1000):
                _migrate_jobs(subset, connection=self.connection, logger=logger)
