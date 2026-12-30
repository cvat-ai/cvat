# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings

from cvat.apps.engine.serializers import UserSerializer
from cvat.apps.engine.user_deletion import USER_DELETION_CANCEL_RULES, UserDeletionCancelRule
from cvat.apps.iam.account_deletion import handle_user_deletion_timers
from cvat.apps.iam.models import User, UserDeletionReason, UserDeletionTimer


def _on_day(day: int):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=day)
    return patch("django.utils.timezone.now", return_value=now)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class UserRequestedDeletionTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="olivia", email="olivia@example.com", is_active=False
        )
        UserDeletionTimer.objects.create(
            user=self.user,
            reason=UserDeletionReason.USER_REQUEST,
            retention_days=14,
            extra_notification_days=[11],
        )

    def test_user_is_notified_twice_and_deleted(self):
        with _on_day(0):
            handle_user_deletion_timers()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("in 14 days", mail.outbox[0].body)

        with _on_day(11):
            handle_user_deletion_timers()
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn("in 3 days", mail.outbox[1].body)

        with _on_day(15):
            handle_user_deletion_timers()
        self.assertTrue(User.objects.filter(username="olivia").exists())

        with _on_day(15):
            call_command("handleuserdeletiontimers", "--max-users-to-remove=1")
        self.assertFalse(User.objects.filter(username="olivia").exists())
        self.assertEqual(len(mail.outbox), 2)

    def test_user_who_changed_their_mind_is_not_deleted(self):
        with _on_day(0):
            handle_user_deletion_timers()
        self.assertEqual(len(mail.outbox), 1)

        serializer = UserSerializer(
            self.user, data={"is_active": True}, partial=True, context={"request": None}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()

        with _on_day(11):
            handle_user_deletion_timers(max_users_to_remove=1)
        with _on_day(15):
            handle_user_deletion_timers(max_users_to_remove=1)

        self.assertTrue(User.objects.filter(username="olivia", is_active=True).exists())
        self.assertEqual(len(mail.outbox), 1)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class InactiveUserDeletionTestCase(TestCase):
    def setUp(self):
        # the template of the inactivity email is not a part of this package
        get_adapter = patch("cvat.apps.iam.account_deletion.get_adapter")
        self.send_mail = get_adapter.start().return_value.send_mail
        self.addCleanup(get_adapter.stop)

        self.user = User.objects.create_user(username="olivia", email="olivia@example.com")
        UserDeletionTimer.objects.create(
            user=self.user,
            reason=UserDeletionReason.INACTIVITY,
            retention_days=30,
            extra_notification_days=[14],
        )

    def _get_sent_emails(self) -> list[tuple[str, str]]:
        return [
            (template, context["retention_period"])
            for template, _, context in (call.args for call in self.send_mail.call_args_list)
        ]

    def test_user_is_notified_twice_and_deleted(self):
        with _on_day(0):
            handle_user_deletion_timers()
        self.assertEqual(self._get_sent_emails(), [("account_deletion/inactivity", "30 days")])

        with _on_day(14):
            handle_user_deletion_timers()
        self.assertEqual(
            self._get_sent_emails(),
            [
                ("account_deletion/inactivity", "30 days"),
                ("account_deletion/inactivity", "16 days"),
            ],
        )

        with _on_day(31):
            handle_user_deletion_timers()
        self.assertTrue(User.objects.filter(username="olivia").exists())

        with _on_day(31):
            handle_user_deletion_timers(max_users_to_remove=1)
        self.assertFalse(User.objects.filter(username="olivia").exists())

    def test_user_who_came_back_is_not_deleted(self):
        class SignedInRule(UserDeletionCancelRule):
            reason = UserDeletionReason.INACTIVITY

            def is_cancelled(self, user: User) -> bool:
                return user.last_login is not None

        SignedInRule.register_rule()
        self.addCleanup(USER_DELETION_CANCEL_RULES.remove, SignedInRule)
        with _on_day(0):
            handle_user_deletion_timers()
        with _on_day(14):
            handle_user_deletion_timers()

        User.objects.filter(username="olivia").update(
            last_login=datetime(2026, 1, 20, tzinfo=timezone.utc)
        )
        with _on_day(31):
            handle_user_deletion_timers(max_users_to_remove=1)

        self.assertTrue(User.objects.filter(username="olivia").exists())
