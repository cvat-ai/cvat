# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from django.apps.registry import Apps
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.exceptions import IrreversibleError

from cvat.apps.engine.utils import take_by

_BATCH_SIZE = 1000


def remove_cuboid_requirements(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    QualityRequirement = apps.get_model("quality_control", "QualityRequirement")
    cuboids = QualityRequirement.objects.using(schema_editor.connection.alias).filter(
        annotation_type="cuboid"
    )
    # Older versions resolve all root requirements, even disabled ones, and expect
    # comparison parameters that cuboid requirements leave unset.
    modified = cuboids.exclude(
        parent__isnull=True,
        children__isnull=True,
        name__regex=r"^Base cuboid( \([0-9]+\))?$",
        attribute_comparison__isnull=True,
        enabled=False,
        filter="",
        target_metric="accuracy",
        target_metric_threshold=0.7,
        similarity_metric="iou",
        iou_threshold=0.4,
        compare_attributes=False,
    )
    if modified.exists():
        raise IrreversibleError(
            "Remove custom cuboid requirements and reset the base cuboid requirements "
            "to their disabled defaults before rolling back."
        )

    ids = cuboids.values_list("pk", flat=True).iterator(chunk_size=_BATCH_SIZE)
    for batch in take_by(ids, _BATCH_SIZE):
        cuboids.filter(pk__in=batch).delete()


class Migration(migrations.Migration):
    dependencies = [("quality_control", "0020_qualityreport_version")]
    operations = [
        migrations.AlterField(
            model_name="qualityrequirement",
            name="annotation_type",
            field=models.CharField(
                blank=True,
                null=True,
                max_length=32,
                choices=[
                    ("tag", "Tag"),
                    ("rectangle", "Rectangle"),
                    ("skeleton", "Skeleton"),
                    ("skeleton_keypoint", "Skeleton Keypoint"),
                    ("points", "Points"),
                    ("polyline", "Polyline"),
                    ("mask", "Mask"),
                    ("polygon", "Polygon"),
                    ("ellipse", "Ellipse"),
                    ("cuboid", "Cuboid"),
                ],
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, remove_cuboid_requirements),
    ]
