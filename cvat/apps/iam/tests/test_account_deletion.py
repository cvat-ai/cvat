# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.response import Response
from rest_framework.test import APIClient

from cvat.apps.engine.serializers import UserSerializer
from cvat.apps.engine.user_deletion import USER_DELETION_CANCEL_RULES, UserDeletionCancelRule
from cvat.apps.iam.account_deletion import handle_user_deletion_timers
from cvat.apps.iam.models import User, UserDeletionReason, UserDeletionTimer

CACHES_WITH_THROTTLING_PER_RUN = {
    **settings.CACHES,
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
}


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


@override_settings(
    ACCOUNT_EMAIL_VERIFICATION="none",
    CACHES=CACHES_WITH_THROTTLING_PER_RUN,
)
class AccountDeletionAPITestCase(TestCase):
    client_class = APIClient
    password = "$Test357Test%"

    def setUp(self):
        self.user = User.objects.create_user(
            username="olivia", email="olivia@example.com", password=self.password
        )

    def _schedule_deletion(self, *, client: APIClient, user: User) -> Response:
        return client.post(f"/api/users/{user.id}/schedule_deletion")

    def _sign_in(self, **credentials: str) -> Response:
        return APIClient().post(
            "/api/auth/login", {"password": self.password, **credentials}, format="json"
        )

    def _cancel_deletion(self, *, client: APIClient, ticket: str) -> Response:
        return client.post("/api/auth/account-deletion/cancel", {"ticket": ticket}, format="json")

    def _get_ticket(self) -> str:
        self.client.force_login(self.user)
        self.assertEqual(
            self._schedule_deletion(client=self.client, user=self.user).status_code, 202
        )
        return self._sign_in(username="olivia").json()["ticket"]

    def test_user_can_schedule_own_deletion(self):
        self.client.force_login(self.user)

        with _on_day(0):
            response = self._schedule_deletion(client=self.client, user=self.user)

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"deletion_date": "2026-01-15T00:00:00Z"})
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        db_timer = UserDeletionTimer.objects.get(user=self.user)
        self.assertEqual(db_timer.reason, UserDeletionReason.USER_REQUEST)
        self.assertIsNone(db_timer.base_timestamp)
        self.assertEqual(db_timer.retention_days, 14)
        self.assertEqual(db_timer.extra_notification_days, [11])
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_admin_can_schedule_deletion_of_another_user(self):
        admin = User.objects.create_superuser(username="admin", email="admin@example.com")
        self.client.force_login(admin)

        response = self._schedule_deletion(client=self.client, user=self.user)

        self.assertEqual(response.status_code, 202)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertEqual(self.client.get("/api/users/self").json()["username"], "admin")

        response = self._schedule_deletion(client=self.client, user=self.user)
        self.assertEqual(response.status_code, 400)

    def test_user_can_not_schedule_deletion_of_another_user(self):
        self.client.force_login(
            User.objects.create_user(username="jonas", email="jonas@example.com")
        )

        response = self._schedule_deletion(client=self.client, user=self.user)

        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

    def test_deletion_of_blocked_user_can_not_be_scheduled(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        admin = User.objects.create_superuser(username="admin", email="admin@example.com")
        self.client.force_login(admin)

        response = self._schedule_deletion(client=self.client, user=self.user)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(UserDeletionTimer.objects.exists())

    def test_user_can_sign_in_and_cancel_deletion(self):
        self._get_ticket()

        for credentials in ({"username": "olivia"}, {"email": "olivia@example.com"}):
            with self.subTest(credentials=credentials):
                response = self._sign_in(**credentials)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()["code"], "account_pending_deletion")
                self.assertEqual(response.json()["username"], "olivia")

        client = APIClient()
        response = self._cancel_deletion(client=client, ticket=response.json()["ticket"])

        self.assertEqual(response.status_code, 204)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertFalse(UserDeletionTimer.objects.exists())
        self.assertEqual(client.get("/api/users/self").status_code, 401)
        self.assertEqual(self._sign_in(username="olivia").status_code, 200)

    def test_ticket_is_not_given_with_wrong_password(self):
        self._get_ticket()

        response = self._sign_in(username="olivia", password="wrong")

        self.assertEqual(response.status_code, 400)
        self.assertNotIn("ticket", response.json())

    def test_blocked_user_gets_no_ticket(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)

        response = self._sign_in(username="olivia")

        self.assertEqual(response.status_code, 400)
        self.assertNotIn("ticket", response.json())

    def test_deletion_is_not_cancelled_with_bad_ticket(self):
        ticket = self._get_ticket()

        response = self._cancel_deletion(client=APIClient(), ticket=ticket + "x")
        self.assertEqual(response.status_code, 400)

        with patch("django.core.signing.time.time", return_value=time.time() + 11 * 60):
            response = self._cancel_deletion(client=APIClient(), ticket=ticket)
        self.assertEqual(response.status_code, 400)

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertTrue(UserDeletionTimer.objects.exists())

    def test_deletion_is_not_cancelled_when_admin_blocked_user(self):
        ticket = self._get_ticket()
        UserDeletionTimer.objects.all().delete()

        response = self._cancel_deletion(client=APIClient(), ticket=ticket)

        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
