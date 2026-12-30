# Copyright (C) 2022 Intel Corporation
# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from allauth.account import app_settings as allauth_settings
from allauth.account.adapter import get_adapter
from allauth.account.auth_backends import AuthenticationBackend
from allauth.account.utils import filter_users_by_email, setup_user_email
from dj_rest_auth.registration.serializers import RegisterSerializer
from dj_rest_auth.serializers import (
    LoginSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetSerializer,
)
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from cvat.apps.engine.serializers import BasicUserSerializer
from cvat.apps.iam.account_deletion import (
    cancel_user_deletion,
    raise_if_account_pending_deletion,
)
from cvat.apps.iam.email_validation import run_email_validators
from cvat.apps.iam.forms import ResetPasswordFormEx
from cvat.apps.iam.models import User, UserCreationMethod, UserDeletionTimer
from cvat.apps.iam.password_validation import (
    DEFAULT_MAX_PASSWORD_LENGTH,
    DEFAULT_MIN_PASSWORD_LENGTH,
)
from cvat.apps.iam.utils import get_dummy_or_regular_user, is_signup_email_required


class RegisterSerializerEx(RegisterSerializer):
    # workaround for https://github.com/iMerica/dj-rest-auth/issues/707
    email = serializers.EmailField(
        required=is_signup_email_required(), max_length=allauth_settings.EMAIL_MAX_LENGTH
    )
    # Override the upstream password fields to expose CVAT's explicit password
    # length contract in the API schema and enforce it at the serializer boundary.
    password1 = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
        trim_whitespace=False,
        min_length=DEFAULT_MIN_PASSWORD_LENGTH,
        max_length=DEFAULT_MAX_PASSWORD_LENGTH,
    )
    password2 = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
        trim_whitespace=False,
        min_length=DEFAULT_MIN_PASSWORD_LENGTH,
        max_length=DEFAULT_MAX_PASSWORD_LENGTH,
    )

    first_name = serializers.CharField(
        required=False, max_length=User._meta.get_field("first_name").max_length
    )
    last_name = serializers.CharField(
        required=False, max_length=User._meta.get_field("last_name").max_length
    )

    email_verification_required = serializers.SerializerMethodField()
    key = serializers.SerializerMethodField()

    @extend_schema_field(serializers.BooleanField)
    def get_email_verification_required(self, obj: dict | User) -> bool:
        return (
            allauth_settings.EMAIL_VERIFICATION
            == allauth_settings.EmailVerificationMethod.MANDATORY
        )

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_key(self, obj: dict | User) -> str | None:
        key = None
        if (
            isinstance(obj, User)
            and allauth_settings.EMAIL_VERIFICATION
            != allauth_settings.EmailVerificationMethod.MANDATORY
        ):
            key = obj.auth_token.key
        return key

    def get_cleaned_data(self):
        data = super().get_cleaned_data()
        data.update(
            {
                "first_name": self.validated_data.get("first_name", ""),
                "last_name": self.validated_data.get("last_name", ""),
            }
        )

        return data

    def save(self, request):
        adapter = get_adapter()
        self.cleaned_data = self.get_cleaned_data()

        dummy_user, regular_user = get_dummy_or_regular_user(self.cleaned_data["email"])
        # A regular user registered via standard sign-up or social login method;
        # has an unverified email address
        if regular_user:
            raise serializers.ValidationError(
                _("A user is already registered with this e-mail address.")
            )

        if not dummy_user:
            run_email_validators(self.cleaned_data["email"])

        # Allow to overwrite data for dummy users
        user = dummy_user or adapter.new_user(request)
        user.created_via = UserCreationMethod.REGISTRATION

        user = adapter.save_user(request, user, self, commit=False)
        if "password1" in self.cleaned_data:
            try:
                adapter.clean_password(self.cleaned_data["password1"], user=user)
            except DjangoValidationError as exc:
                raise serializers.ValidationError(detail=serializers.as_serializer_error(exc))
        user.save()
        self.custom_signup(request, user)

        setup_user_email(request, user, [])
        return user


class PasswordResetSerializerEx(PasswordResetSerializer):
    @property
    def password_reset_form_class(self):
        return ResetPasswordFormEx

    def get_email_options(self):
        domain = None
        if hasattr(settings, "UI_HOST") and settings.UI_HOST:
            domain = settings.UI_HOST
            if hasattr(settings, "UI_PORT") and settings.UI_PORT:
                domain += ":{}".format(settings.UI_PORT)
        return {"domain_override": domain}


@extend_schema_serializer(component_name="PasswordResetConfirm")
class PasswordResetConfirmSerializerEx(PasswordResetConfirmSerializer):
    # Keep CVAT's password length policy independent from dj-rest-auth defaults.
    new_password1 = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
        trim_whitespace=False,
        min_length=DEFAULT_MIN_PASSWORD_LENGTH,
        max_length=DEFAULT_MAX_PASSWORD_LENGTH,
    )
    new_password2 = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
        trim_whitespace=False,
        min_length=DEFAULT_MIN_PASSWORD_LENGTH,
        max_length=DEFAULT_MAX_PASSWORD_LENGTH,
    )


@extend_schema_serializer(component_name="PasswordChange")
class PasswordChangeSerializerEx(PasswordChangeSerializer):
    # Keep old password uncapped here so existing users are not blocked by serializer limits.
    old_password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
        trim_whitespace=False,
    )
    # Keep CVAT's password length policy independent from dj-rest-auth defaults.
    new_password1 = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
        trim_whitespace=False,
        min_length=DEFAULT_MIN_PASSWORD_LENGTH,
        max_length=DEFAULT_MAX_PASSWORD_LENGTH,
    )
    new_password2 = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
        trim_whitespace=False,
        min_length=DEFAULT_MIN_PASSWORD_LENGTH,
        max_length=DEFAULT_MAX_PASSWORD_LENGTH,
    )


class LoginSerializerEx(LoginSerializer):
    def authenticate(self, **kwargs: str) -> User | None:
        # NOTE: how a user scheduled for deletion gets a cancel ticket at sign-in.
        # 1. Django's ModelBackend and allauth's backend return nothing for an inactive user.
        #    So such a user looks like a wrong password here, and dj-rest-auth never calls
        #    validate_auth_user_status for them.
        # 2. allauth's backend keeps a user whose password is right but who is inactive in
        #    a per-thread stash. We read the stash after the authentication to find that user.
        # 3. The stash is cleared first because it outlives a request. Threads are reused, and
        #    other callers of authenticate(), such as basic auth, fill it and never read it.
        #    Without the clearing, a failed sign-in could get somebody else's ticket.
        # 4. unstash_authenticated_user() is not a documented part of allauth. We decided to
        #    use it regardless: allauth's own DefaultAccountAdapter.authenticate() does the
        #    same three steps.
        AuthenticationBackend.unstash_authenticated_user()
        user = super().authenticate(**kwargs)

        stashed_user = AuthenticationBackend.unstash_authenticated_user()
        if user is None and stashed_user is not None:
            raise_if_account_pending_deletion(user=stashed_user)

        return user

    @staticmethod
    def validate_auth_user_status(user: User) -> None:
        raise_if_account_pending_deletion(user=user)
        LoginSerializer.validate_auth_user_status(user)

    def get_auth_user_using_allauth(self, username, email, password):

        def is_email_authentication():
            return allauth_settings.LOGIN_METHODS == {allauth_settings.LoginMethod.EMAIL}

        def is_username_authentication():
            return allauth_settings.LOGIN_METHODS == {allauth_settings.LoginMethod.USERNAME}

        # check that the server settings match the request
        if is_username_authentication() and not username and email:
            raise ValidationError(
                "Attempt to authenticate with email/password. "
                "But username/password are used for authentication on the server. "
                "Please check your server configuration ACCOUNT_LOGIN_METHODS."
            )

        if is_email_authentication() and not email and username:
            raise ValidationError(
                "Attempt to authenticate with username/password. "
                "But email/password are used for authentication on the server. "
                "Please check your server configuration ACCOUNT_LOGIN_METHODS."
            )

        # Authentication through email
        if is_email_authentication():
            return self._validate_email(email, password)

        # Authentication through username
        if is_username_authentication():
            return self._validate_username(username, password)

        # Authentication through either username or email
        if email:
            users = filter_users_by_email(email)
            if not users or len(users) > 1:
                raise ValidationError("Unable to login with provided credentials")

        return self._validate_username_email(username, email, password)


class CancelAccountDeletionSerializer(serializers.Serializer):
    ticket = serializers.CharField(
        help_text="The ticket from the response to a sign-in of an account scheduled for deletion",
    )

    def save(self) -> None:
        cancel_user_deletion(ticket=self.validated_data["ticket"])


class UserDeletionTimerReadSerializer(serializers.ModelSerializer):
    user = BasicUserSerializer()

    class Meta:
        model = UserDeletionTimer
        fields = (
            "id",
            "user",
            "reason",
            "base_timestamp",
            "last_notification_sent_date",
            "extra_notification_days",
            "retention_days",
            "refusal_notification_sent_at",
        )
        read_only_fields = fields


class ScheduledUserDeletionSerializer(serializers.Serializer):
    deletion_date = serializers.DateTimeField()


class UserDeletionBlockersSerializer(serializers.Serializer):
    detail = serializers.CharField()
    blockers = serializers.DictField(
        child=serializers.ListField(child=serializers.DictField()),
        help_text="The details of each blocker, grouped by the blocker code",
    )


class AccountPendingDeletionSerializer(serializers.Serializer):
    code = serializers.CharField(help_text="Always 'account_pending_deletion'")
    detail = serializers.CharField()
    username = serializers.CharField()
    deletion_date = serializers.DateTimeField()
    ticket = serializers.CharField(
        help_text="A short-lived ticket to cancel the deletion with /api/auth/account-deletion/cancel",
    )
