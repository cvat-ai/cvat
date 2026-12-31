---
title: 'CVAT Online FAQ'
linkTitle: 'CVAT Online FAQ'
description: 'Answers to questions about CVAT Online accounts, billing, and annotation.'
products:
  - online
---

## Account

### How do I change my account's email address?

1. Open the [support form][support-form] and enter your current account email as the contact address.
2. Include the new email address you want to use. It must not belong to another CVAT account.
3. When CVAT Support replies, confirm the change from your current address.

If you have lost access to your registered address, explain this in the form and tell CVAT Support how to reach you.

To receive invoices at a different address, you can {{< ilink
  `/docs/account_management/subscription-management#how-to-update-vattax-information-and-other-details-for-upcoming-invoices-from-cvat-online`
  "update your billing email" >}}.

### Why did I receive an account inactivity notice? {#account-inactivity-notice}

CVAT Online may schedule an account for deletion after more than 365 days without recorded activity
if its personal workspace is on the Free plan. The first notice usually gives you 30 days to sign in.
A reminder shows how much time remains.

To keep your account and its data, [sign in to CVAT Online](https://app.cvat.ai/) before the deadline in your notice.
Use the account registered to the email address that received it.

If you use CVAT regularly, you may be signed in to a different account
or using your organization's self-hosted instance.

If you cannot sign in or you keep receiving notices after signing in to that account,
use the [support form][support-form] and include the affected username or email address.
If your notice is about an expired subscription, see
{{< ilink "/docs/account_management/subscription-management/plan-expiration" "Plan expiration" >}}.

### How do I delete my account?

Open your profile, select **Delete account** on the **Profile** tab, and confirm with your username.
Your account is deactivated right away and deleted after 14 days.
Until then, you can sign in and select **Cancel deletion**.

Deleting your account permanently deletes the data in your personal workspace
and the organizations where you are the only member. Support cannot recover it.
First {{< ilink "/docs/dataset_management/backup#create-backup" "back up any tasks or projects you want to keep" >}}.

You cannot delete your account while you own an organization with other members or pending invitations,
or while you or an organization you own have a paid plan. A canceled plan counts until its paid period ends.
If you can't wait, ask CVAT Support to end the plan sooner through the [support form][support-form].

For the steps and details, see {{< ilink "/docs/account_management/delete-account" "Delete account" >}}.

## Subscriptions and billing

These questions are answered on the Subscription management page:

- {{< ilink "/docs/account_management/subscription-management#adding-and-removing-team-members"
  "Why am I still paying for the same number of seats after removing a team member?" >}}
- {{< ilink "/docs/account_management/subscription-management#how-to-change-the-plan-from-solo-to-team"
  "How do I move from Solo to Team?" >}}
- {{< ilink "/docs/account_management/subscription-management#where-can-i-find-my-invoices"
  "Where can I get an invoice after canceling my plan?" >}}
- {{< ilink "/docs/account_management/subscription-management#can-a-paid-invoice-be-modified"
  "Can I change the details on a paid invoice?" >}}

## Annotation

### Can I use the Segment Anything 2 tracker in my organization? {#can-i-use-the-sam-2-tracker-in-my-organization}

Yes. You can run the agent on your own hardware and register the tracker in either
your personal workspace or your organization. To share it with your team, set `ORG_SLUG`
to your organization's **Short name** in the Docker Compose `.env` file before starting the agent.

See the {{< ilink
  "/docs/annotation/auto-annotation/segment-anything-2-tracker#ai-agent-sam2-tracker-cvat-online--enterprise"
  "Segment Anything 2 setup instructions" >}}
and the {{< ilink "/docs/guides/compose-agents-userguide#environment-configuration" "Docker Compose settings" >}}.

[support-form]: https://youtrack.cvat.ai/form/447d9c98-ab4b-466e-bf9d-004f01b22f73
