# Copyright (C) 2021-2022 Intel Corporation
# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class UserCreationMethod(models.TextChoices):
    """How the account's credentials were first established."""

    REGISTRATION = "registration"
    SOCIAL = "social"
    SSO = "sso", "SSO"
    LDAP = "ldap", "LDAP"
    INVITATION = "invitation"


class User(AbstractUser):
    created_via = models.CharField(max_length=32, choices=UserCreationMethod.choices, null=True)

    class Meta(AbstractUser.Meta):
        db_table = "auth_user"


def validate_notifications_schedule(value):
    if not isinstance(value, list):
        raise ValidationError("Field 'extra_notification_days' must be a list.")

    if any(not isinstance(v, int) or v <= 0 for v in value):
        raise ValidationError(
            "Each member of 'extra_notification_days' must be a positive integer."
        )

    if any(value[i] >= value[i + 1] for i in range(len(value) - 1)):
        raise ValidationError("Elements of 'notifications_schedule' must be ascending order.")


class UserDeletionTimer(models.Model):
    id = models.BigAutoField(primary_key=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    base_timestamp = models.DateTimeField()
    last_notification_sent_date = models.DateTimeField(null=True, blank=True)
    extra_notification_days = models.JSONField(
        default=list, validators=[validate_notifications_schedule]
    )
    retention_days = models.PositiveIntegerField()

    @property
    def is_eligible_for_deletion(self) -> bool:
        return (
            self.last_notification_sent_date is not None
            and not len(self.extra_notification_days)
            and self.base_timestamp + timedelta(days=self.retention_days) <= timezone.now()
        )

    def stringify_user(self) -> str:
        return f"user #{self.user.id} '{self.user.username}'"

    def should_send_email(self) -> bool:
        if not self.last_notification_sent_date:
            return True

        if self.extra_notification_days:
            next_notification_day = self.extra_notification_days[0]
            return self.base_timestamp + timedelta(days=next_notification_day) <= timezone.now()

        return False
