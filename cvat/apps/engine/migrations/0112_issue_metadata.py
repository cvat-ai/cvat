# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("engine", "0111_relatedfile_calibration_matrices")]

    operations = [
        migrations.AddField(
            model_name="issue",
            name="metadata",
            field=models.JSONField(blank=True, null=True),
        ),
    ]
