# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("iam", "0005_userdeletiontimer"),
    ]

    operations = [
        migrations.AddField(
            model_name="userdeletiontimer",
            name="reason",
            field=models.CharField(
                choices=[("inactivity", "Inactivity"), ("user_request", "User Request")],
                default="inactivity",
                max_length=32,
            ),
            preserve_default=False,
        ),
        migrations.AlterField(
            model_name="userdeletiontimer",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AlterField(
            model_name="userdeletiontimer",
            name="base_timestamp",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="userdeletiontimer",
            name="refusal_notification_sent_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="userdeletiontimer",
            constraint=models.UniqueConstraint(
                fields=("user", "reason"), name="unique_user_deletion_timer_reason"
            ),
        ),
    ]
