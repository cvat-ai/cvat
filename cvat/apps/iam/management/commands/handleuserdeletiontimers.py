# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from django.core.management.base import BaseCommand, CommandError

from cvat.apps.iam.account_deletion import handle_user_deletion_timers


class Command(BaseCommand):
    help = "Notify users scheduled for deletion and delete those whose retention period is over."

    def add_arguments(self, parser):
        parser.add_argument(
            "--max-users-to-remove",
            type=int,
            default=0,
            help="The maximum number of scheduled users that may be deleted.",
        )
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        max_users_to_remove = options["max_users_to_remove"]
        if max_users_to_remove < 0:
            raise CommandError("'--max-users-to-remove' must be a non-negative integer.")

        crashed_timer_ids = handle_user_deletion_timers(
            max_users_to_remove=max_users_to_remove, dry_run=options["dry_run"]
        )
        if crashed_timer_ids:
            raise CommandError(f"Failed to handle deletion timers: {crashed_timer_ids}")
