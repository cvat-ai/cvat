# Copyright (C) 2021-2022 Intel Corporation
# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import functools

from allauth.account import app_settings as allauth_settings
from allauth.account.internal.flows.email_verification import send_verification_email_for_user
from allauth.account.models import EmailAddress
from allauth.account.views import ConfirmEmailView
from dj_rest_auth.registration.views import RegisterView
from dj_rest_auth.views import LoginView
from django.conf import settings
from django.http import Http404, HttpResponse, HttpResponseBadRequest, HttpResponseRedirect
from django.views.decorators.http import etag as django_etag
from drf_spectacular.contrib.rest_auth import get_token_serializer_class
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status, views
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.engine.log import ServerLogManager

from .serializers import AccountPendingDeletionSerializer, CancelAccountDeletionSerializer
from .utils import get_opa_bundle

slogger = ServerLogManager(__name__)


class LoginViewEx(LoginView):
    """
    Check the credentials and return the REST Token
    if the credentials are valid and authenticated.
    If email verification is enabled and the user has the unverified email,
    an email with a confirmation link will be sent.
    Calls Django Auth login method to register User ID
    in Django session framework.

    Accept the following POST parameters: username, email, password
    Return the REST Framework Token Object's key.
    """

    @extend_schema(
        responses={
            "200": get_token_serializer_class(),
            "403": OpenApiResponse(
                AccountPendingDeletionSerializer,
                description="The account is scheduled for deletion",
            ),
        }
    )
    def post(self, request, *args, **kwargs):
        self.request = request
        self.serializer = self.get_serializer(data=self.request.data)
        try:
            self.serializer.is_valid(raise_exception=True)
        except ValidationError:
            user = self.serializer.get_auth_user(
                self.serializer.data.get("username"),
                self.serializer.data.get("email"),
                self.serializer.data.get("password"),
            )
            if not user:
                raise

            # Check that user's email is verified.
            # If not, send a verification email.
            if EmailAddress.objects.filter(user=user, primary=True, verified=True).exists():
                raise

            send_verification_email_for_user(request, user)
            # we cannot use redirect to ACCOUNT_EMAIL_VERIFICATION_SENT_REDIRECT_URL here
            # because redirect will make a POST request and we'll get a 404 code
            # (although in the browser request method will be displayed like GET)
            return HttpResponseBadRequest("Unverified email")
        except APIException:
            raise
        # FUTURE-TODO: check why we need to handle exceptions here
        except Exception as ex:
            slogger.glob.warning(str(ex), exc_info=True)

        self.login()
        return self.get_response()


class CancelAccountDeletionView(views.APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="Cancel the deletion of an account",
        request=CancelAccountDeletionSerializer,
        responses={
            "204": OpenApiResponse(description="The deletion has been cancelled"),
            "400": OpenApiResponse(
                description="The ticket is invalid or expired, "
                "or the account is not scheduled for deletion"
            ),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = CancelAccountDeletionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()

        return Response(status=status.HTTP_204_NO_CONTENT)


class RegisterViewEx(RegisterView):
    def get_response_data(self, user):
        serializer = self.get_serializer(user)
        return serializer.data


def _etag(etag_func):
    """
    Decorator to support conditional retrieval (or change)
    for a Django Rest Framework's ViewSet.
    It calls Django's original decorator but pass correct request object to it.
    Django's original decorator doesn't work with DRF request object.
    """

    def decorator(func):
        @functools.wraps(func)
        def wrapper(obj_self, request, *args, **kwargs):
            drf_request = request
            wsgi_request = request._request

            @django_etag(etag_func=etag_func)
            def patched_viewset_method(*_args, **_kwargs):
                """Call original viewset method with correct type of request"""
                return func(obj_self, drf_request, *args, **kwargs)

            return patched_viewset_method(wsgi_request, *args, **kwargs)

        return wrapper

    return decorator


class RulesView(views.APIView):
    serializer_class = None
    permission_classes = [AllowAny]
    authentication_classes = []

    @_etag(lambda request: get_opa_bundle()[1])
    def get(self, request):
        return HttpResponse(get_opa_bundle()[0], content_type="application/x-tar")


class ConfirmEmailViewEx(ConfirmEmailView):
    template_name = "account/email/email_confirmation_signup_message.html"

    def get(self, *args, **kwargs):
        try:
            if not allauth_settings.CONFIRM_EMAIL_ON_GET:
                return super().get(*args, **kwargs)
            return self.post(*args, **kwargs)
        except Http404:
            return HttpResponseRedirect(settings.INCORRECT_EMAIL_CONFIRMATION_URL)
