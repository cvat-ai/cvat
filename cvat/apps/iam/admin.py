# Copyright (C) 2021-2022 Intel Corporation
# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group
from django.db import transaction
from django.utils.translation import gettext_lazy as _

from cvat.apps.engine.models import Profile
from cvat.apps.iam.account_deletion import delete_user_requested_deletion_timers
from cvat.apps.iam.models import User, UserDeletionTimer


class ProfileInline(admin.StackedInline):
    model = Profile

    fieldsets = ((None, {"fields": ("has_analytics_access",)}),)


class UserDeletionTimerInline(admin.TabularInline):
    model = UserDeletionTimer
    extra = 0
    fields = (
        "reason",
        "deletion_date",
        "last_notification_sent_date",
        "refusal_notification_sent_at",
    )
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class CustomUserAdmin(UserAdmin):
    inlines = (ProfileInline, UserDeletionTimerInline)
    list_display = ("username", "email", "first_name", "last_name", "is_active", "is_staff")
    readonly_fields = ("created_via", "is_active")
    fieldsets = (
        (None, {"fields": ("username", "password", "created_via")}),
        (_("Personal info"), {"fields": ("first_name", "last_name", "email")}),
        (
            _("Permissions"),
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                )
            },
        ),
        (_("Important dates"), {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("username", "email", "password1", "password2"),
            },
        ),
    )
    actions = ["user_activate", "user_deactivate"]

    @admin.action(permissions=["change"], description=_("Mark selected users as active"))
    def user_activate(self, request, queryset):
        self._set_is_active(queryset=queryset, is_active=True)

    @admin.action(permissions=["change"], description=_("Mark selected users as not active"))
    def user_deactivate(self, request, queryset):
        self._set_is_active(queryset=queryset, is_active=False)

    @transaction.atomic
    def _set_is_active(self, queryset, is_active):
        user_ids = list(queryset.values_list("pk", flat=True))
        User.objects.filter(pk__in=user_ids).update(is_active=is_active)
        delete_user_requested_deletion_timers(user_ids)


class CustomGroupAdmin(GroupAdmin):
    fieldsets = ((None, {"fields": ("name",)}),)


admin.site.unregister(Group)
admin.site.register(User, CustomUserAdmin)
admin.site.register(Group, CustomGroupAdmin)
