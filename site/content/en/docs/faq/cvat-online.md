---
title: 'CVAT Online FAQ'
linkTitle: 'CVAT Online FAQ'
description: 'Answers to questions about CVAT Online accounts, billing, and annotation.'
products:
  - online
---

## Account

### How do I change my registered email address?

Email [CVAT Support](mailto:support@cvat.ai) from your currently registered address and
confirm the new address you want to use. Each CVAT account needs its own email address.
If you have lost access to the registered address, contact support and explain the situation.

If you only want invoices sent to a different address, you can
{{< ilink "/docs/account_management/subscription-management#how-to-update-vattax-information-and-other-details-for-upcoming-invoices-from-cvat-online" "update your billing email" >}}.

### Why did I receive an account inactivity notice? {#account-inactivity-notice}

To keep your account and its data, [sign in to CVAT Online](https://app.cvat.ai/) before
the deadline in the email. Use the account registered to the address that received the notice.
If you already use CVAT regularly, check which account you are signed in to and whether
you usually work on CVAT Online or on your organization's self-hosted instance.

If you cannot sign in or you keep receiving notices after signing in to that account, email
[CVAT Support](mailto:support@cvat.ai) with the affected username or email address.
If your notice is about an expired subscription, see
{{< ilink "/docs/account_management/subscription-management/plan-expiration" "Plan expiration" >}}.

### How do I delete my account?

If you want to stop future subscription renewals, you can
{{< ilink "/docs/account_management/subscription-management#how-to-cancel-any-plan" "cancel your plan" >}}
and keep your account.

Deleting your account permanently deletes the data it owns. Support cannot recover it.
First {{< ilink "/docs/dataset_management/backup#create-backup" "back up any tasks or projects you want to keep" >}}.
Then email [CVAT Support](mailto:support@cvat.ai) from the address registered to the account
and confirm that you want the account deleted.

## Subscriptions and billing

- {{< ilink "/docs/account_management/subscription-management#adding-and-removing-team-members" "Why am I still paying for the same number of seats after removing a team member?" >}}
- {{< ilink "/docs/account_management/subscription-management#how-to-change-the-plan-from-solo-to-team" "How do I move from Solo to Team?" >}}
- {{< ilink "/docs/account_management/subscription-management#where-can-i-find-my-invoices" "Where can I get an invoice after canceling my plan?" >}}
- {{< ilink "/docs/account_management/subscription-management#can-a-paid-invoice-be-modified" "Can I change the details on a paid invoice?" >}}

## Annotation

### Can I use the SAM2 tracker in my organization?

Yes. You can run the SAM2 agent on your own hardware and register the tracker in either
your personal workspace or your organization. To share it with your team, set `ORG_SLUG`
to your organization's slug in the Docker Compose `.env` file before starting the agent.

See the {{< ilink "/docs/annotation/auto-annotation/segment-anything-2-tracker#ai-agent-sam2-tracker-cvat-online--enterprise" "SAM2 setup instructions" >}}
and the {{< ilink "/docs/guides/compose-agents-userguide#environment-configuration" "Docker Compose settings" >}}.
