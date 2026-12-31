# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from allauth.account.adapter import get_adapter
from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from cvat.apps.engine.log import ServerLogManager
from cvat.apps.engine.user_deletion import (
    USER_DELETION_CANCEL_RULES,
    delete_user_with_cleanup,
    validate_user_deletion,
)
from cvat.apps.engine.utils import take_by
from cvat.apps.iam.models import User, UserDeletionReason, UserDeletionTimer

slogger = ServerLogManager(__name__)

WAIT_AFTER_DELETION_DATE = timedelta(days=1)
TIMERS_BATCH_SIZE = 100

CANCEL_TICKET_SALT = "cvat.account-deletion.cancel"
CANCEL_TICKET_MAX_AGE = timedelta(minutes=10)


class AccountPendingDeletion(PermissionDenied):
    pass


def send_account_deletion_email(template: str, user: User, context: dict[str, Any]) -> bool:
    try:
        get_adapter().send_mail(
            f"account_deletion/{template}",
            user.email,
            {"user": user, "site_url": settings.CVAT_BASE_URL, **context},
        )
    except Exception:
        slogger.glob.exception(f"Failed to send '{template}' email to user #{user.id}")
        return False

    return True


def delete_user_requested_deletion_timers(user_ids: Iterable[int]) -> None:
    UserDeletionTimer.objects.filter(
        user_id__in=user_ids, reason=UserDeletionReason.USER_REQUEST
    ).delete()


@transaction.atomic
def request_user_deletion(user_id: int) -> UserDeletionTimer:
    cooldown_days = settings.ACCOUNT_DELETION_COOLDOWN_DAYS
    reminder_day = cooldown_days - settings.ACCOUNT_DELETION_REMINDER_DAYS_BEFORE

    user = User.objects.get(pk=user_id)
    if UserDeletionTimer.objects.filter(user=user, reason=UserDeletionReason.USER_REQUEST).exists():
        raise ValidationError("The account is already scheduled for deletion")

    if not user.is_active:
        raise ValidationError("The account is deactivated")

    validate_user_deletion(user=user)

    db_timer = UserDeletionTimer.objects.create(
        user=user,
        reason=UserDeletionReason.USER_REQUEST,
        retention_days=cooldown_days,
        extra_notification_days=[reminder_day] if 0 < reminder_day < cooldown_days else [],
    )

    user.is_active = False
    user.save(update_fields=["is_active"])

    return db_timer


def estimate_deletion_date(db_timer: UserDeletionTimer) -> datetime:
    return db_timer.deletion_date or timezone.now() + timedelta(days=db_timer.retention_days)


def get_pending_deletion_timer(user: User) -> UserDeletionTimer | None:
    if user.is_active:
        return None

    return UserDeletionTimer.objects.filter(
        user=user, reason=UserDeletionReason.USER_REQUEST
    ).first()


def make_cancel_ticket(db_timer: UserDeletionTimer) -> str:
    return signing.dumps({"timer": db_timer.id, "user": db_timer.user_id}, salt=CANCEL_TICKET_SALT)


def read_cancel_ticket(ticket: str) -> dict[str, int]:
    try:
        return signing.loads(ticket, salt=CANCEL_TICKET_SALT, max_age=CANCEL_TICKET_MAX_AGE)
    except signing.SignatureExpired as ex:
        raise ValidationError(
            "The sign-in has expired. Sign in again to cancel the deletion."
        ) from ex
    except signing.BadSignature as ex:
        raise ValidationError("The ticket is invalid") from ex


def raise_if_account_pending_deletion(user: User) -> None:
    db_timer = get_pending_deletion_timer(user=user)
    if db_timer is None:
        return

    raise AccountPendingDeletion(
        {
            "code": "account_pending_deletion",
            "detail": "The account is scheduled for deletion",
            "username": user.username,
            "deletion_date": estimate_deletion_date(db_timer=db_timer).isoformat(),
            "ticket": make_cancel_ticket(db_timer=db_timer),
        }
    )


@transaction.atomic
def cancel_user_deletion(ticket: str) -> None:
    payload = read_cancel_ticket(ticket=ticket)

    user = User.objects.filter(pk=payload["user"]).first()
    deleted_timers_count, _ = UserDeletionTimer.objects.filter(
        pk=payload["timer"], user=user, reason=UserDeletionReason.USER_REQUEST
    ).delete()
    if not deleted_timers_count:
        if user and user.is_active:
            raise ValidationError("The deletion has already been cancelled. The account is active.")
        raise ValidationError("This deletion request no longer exists. Sign in again.")

    user.is_active = True
    user.save(update_fields=["is_active"])


def try_to_delete_user(db_timer: UserDeletionTimer, dry_run: bool) -> dict[str, list[int]] | None:
    user_description = db_timer.stringify_user()

    try:
        with transaction.atomic():
            user = User.objects.select_for_update().filter(pk=db_timer.user_id).first()
            for RuleClass in USER_DELETION_CANCEL_RULES:
                if RuleClass.reason == db_timer.reason and RuleClass().is_cancelled(user):
                    slogger.glob.info(f"Deletion of {user_description} was cancelled")
                    return None

            return delete_user_with_cleanup(user_id=db_timer.user_id, dry_run=dry_run)
    except ExceptionGroup as eg:
        codes = ", ".join(error.code for error in eg.exceptions)
        slogger.glob.warning(f"Deletion of {user_description} refused: {codes}")

        if not dry_run and not db_timer.refusal_notification_sent_at:
            is_sent = send_account_deletion_email(
                template="not_deleted",
                user=db_timer.user,
                context={"blockers": {error.code: error.body for error in eg.exceptions}},
            )
            if is_sent:
                db_timer.refusal_notification_sent_at = timezone.now()
                db_timer.save(update_fields=["refusal_notification_sent_at"])

        return None


def notify_about_upcoming_deletion(db_timer: UserDeletionTimer) -> bool:
    now = timezone.now()
    notification_day = 0
    remaining_notification_days = db_timer.extra_notification_days
    if db_timer.last_notification_sent_date:
        notification_day, *remaining_notification_days = db_timer.extra_notification_days

    postponed_base_timestamp = now - timedelta(days=notification_day)
    days_left = db_timer.retention_days - notification_day

    is_sent = send_account_deletion_email(
        db_timer.reason,
        db_timer.user,
        {
            "support_email": "support@cvat.ai",
            "support_ticket": "https://youtrack.cvat.ai/form/447d9c98-ab4b-466e-bf9d-004f01b22f73",
            "retention_period": f"{days_left} day" + ("s" if days_left > 1 else ""),
            "deletion_date": now + timedelta(days=days_left),
        },
    )
    if is_sent:
        db_timer.base_timestamp = postponed_base_timestamp
        db_timer.extra_notification_days = remaining_notification_days
        db_timer.last_notification_sent_date = now
        db_timer.save(
            update_fields=[
                "base_timestamp",
                "extra_notification_days",
                "last_notification_sent_date",
            ]
        )

    return is_sent


def _is_due_for_deletion(db_timer: UserDeletionTimer) -> bool:
    return (
        db_timer.is_eligible_for_deletion
        and db_timer.deletion_date + WAIT_AFTER_DELETION_DATE <= timezone.now()
    )


def handle_user_deletion_timers(max_users_to_remove: int = 0, dry_run: bool = False) -> list[int]:
    if settings.EMAIL_BACKEND is None:
        slogger.glob.warning("Email backend is not configured, deletion timers are not handled")
        return []

    crashed_timer_ids = []

    all_timer_ids = UserDeletionTimer.objects.order_by("pk").values_list("pk", flat=True)
    for timer_ids in take_by(all_timer_ids, TIMERS_BATCH_SIZE):
        db_timers_batch = (
            UserDeletionTimer.objects.select_related("user").filter(pk__in=timer_ids).order_by("pk")
        )
        for db_timer in db_timers_batch:
            user_description = db_timer.stringify_user()
            try:
                if db_timer.should_notify_about_upcoming_deletion():
                    if dry_run:
                        slogger.glob.info(f"Would send deletion notification to {user_description}")
                        continue

                    is_sent = notify_about_upcoming_deletion(db_timer)
                    if is_sent:
                        slogger.glob.info(f"Sent deletion notification to {user_description}")
                    continue

                if max_users_to_remove > 0 and _is_due_for_deletion(db_timer):
                    deleted_resources = try_to_delete_user(db_timer=db_timer, dry_run=dry_run)
                    if deleted_resources is not None:
                        max_users_to_remove -= 1
                        slogger.glob.info(
                            f"{'Would delete' if dry_run else 'Deleted'} {user_description}: "
                            f"{deleted_resources}"
                        )
            except Exception:
                slogger.glob.exception(f"Failed to handle deletion timer #{db_timer.pk}")
                crashed_timer_ids.append(db_timer.pk)

    return crashed_timer_ids
