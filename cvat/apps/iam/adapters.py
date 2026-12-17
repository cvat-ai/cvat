# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from allauth.account.adapter import DefaultAccountAdapter
from django.conf import settings
from django.http import HttpResponseBadRequest, HttpResponseRedirect


class DefaultAccountAdapterEx(DefaultAccountAdapter):
    def respond_email_verification_sent(self, request, user):
        return HttpResponseRedirect(settings.ACCOUNT_EMAIL_VERIFICATION_SENT_REDIRECT_URL)

    def respond_user_inactive(self, request, user):
        # The default implementation redirects to the "account_inactive" page,
        # which is not installed, so a social or SSO login of an inactive user ended with a 500.
        # dj-rest-auth turns this response into a 400 error.
        return HttpResponseBadRequest("User account is disabled.")
