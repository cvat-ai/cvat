# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import re

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.db.models import F, Q


def fix_gt_validation_frame_indices(
    apps: StateApps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    job = apps.get_model("engine", "Job")
    validation_layout = apps.get_model("engine", "ValidationLayout")
    database = schema_editor.connection.alias
    batch_size = 1000
    layouts = (
        job.objects.using(database)
        .filter(
            type="ground_truth",
            segment__type="specific_frames",
            segment__task__data__validation_layout__mode="gt",
            segment__task__data__validation_layout__frames=F("segment__frames"),
        )
        .filter(
            Q(segment__task__data__start_frame__gt=0) | ~Q(segment__task__data__frame_filter="")
        )
        .values_list(
            "segment__task__data__validation_layout__pk",
            "segment__task__data__start_frame",
            "segment__task__data__stop_frame",
            "segment__task__data__frame_filter",
            "segment__frames",
        )
        .iterator(chunk_size=batch_size)
    )

    # The legacy writer copied absolute segment frame numbers into the layout.
    # Disabled frames were already stored as relative indices.
    pending = []
    for layout_id, start, stop, frame_filter, absolute_frames in layouts:
        match = re.search(r"step\s*=\s*([1-9]\d*)", frame_filter)
        step = int(match.group(1)) if match else 1
        if any(
            frame < start or frame > stop or (frame - start) % step for frame in absolute_frames
        ):
            continue

        relative_frames = [(frame - start) // step for frame in absolute_frames]
        if relative_frames == absolute_frames:
            continue

        pending.append(validation_layout(pk=layout_id, frames=relative_frames))
        if len(pending) == batch_size:
            validation_layout.objects.using(database).bulk_update(pending, ["frames"])
            pending.clear()

    if pending:
        validation_layout.objects.using(database).bulk_update(pending, ["frames"])


class Migration(migrations.Migration):
    dependencies = [("engine", "0111_relatedfile_calibration_matrices")]
    operations = [
        # Older readers also expect relative indices, so keep repaired data on rollback.
        migrations.RunPython(fix_gt_validation_frame_indices, migrations.RunPython.noop),
    ]
