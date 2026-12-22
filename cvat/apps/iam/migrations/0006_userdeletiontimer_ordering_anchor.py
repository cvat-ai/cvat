# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from django.db import migrations


class Migration(migrations.Migration):
    # Empty on purpose. A downstream migration that moves existing rows into
    # iam_userdeletiontimer lists this one in run_before, so it always runs
    # before any later change to the table.

    dependencies = [
        ("iam", "0005_userdeletiontimer"),
    ]

    operations = []
