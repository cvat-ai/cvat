---
title: 'Delete account'
linkTitle: 'Delete account'
weight: 8
description: 'How to delete your CVAT account, what can block the deletion, and how to cancel it.'
---

You can delete your own account on the **Profile** tab.
CVAT deactivates the account right away and deletes it after a cooldown period, 14 days by default.
Until then, you can sign in and [cancel the deletion](#cancel-the-deletion).

## Before you delete your account

The following is deleted and cannot be recovered:

- Your account and personal data.
- Projects, tasks, and cloud storages in your personal workspace.
- Organizations where you are the only member, with all their data.

What you created in organizations shared with other people stays there.

To keep a copy of your work,
{{< ilink "/docs/dataset_management/backup#create-backup" "back up your tasks and projects" >}}
before you request the deletion. You cannot open them while the account is deactivated.

## What can block the deletion

You cannot delete your account while any of the following applies:

- **You own an organization with other members or pending invitations.**
  {{< ilink "/docs/account_management/organization#transfer-organization-ownership" "Transfer the organization" >}}
  to a maintainer, or remove its other members and pending invitations.
  If you remove them, the organization is deleted with your account.
- **You, or an organization you own, have a paid plan.** {{< product-badge "online" >}}
  {{< ilink "/docs/account_management/subscription-management#cancel-plan" "Cancel the plan" >}}
  and wait until its paid period ends. If you have already canceled it, you only need to wait.
  If you can't wait, use the [support form][support-form] to ask CVAT Support to end the plan sooner.

![Dialog that lists what blocks the account deletion](/images/account-deletion-blocked.png)

## Request the deletion

1. In the top right corner, select your username, and then select **Profile**.
1. On the **Profile** tab, find **Delete account** and select **Delete account**.

   ![Delete account card on the Profile tab](/images/account-deletion-card.png)

1. Check the dates in the dialog, and then enter your username to confirm.

   ![Dialog that confirms the account deletion](/images/account-deletion-dialog.png)

1. Select **Delete account**.

You are signed out, and the account is deactivated.
Your API tokens and scripts stop working.

## While your account is waiting for deletion

Your work stays where it is, and other people still see you as its owner, assignee, or author.
They see **(deactivated)** after your username and cannot select you as an assignee
or as the new owner of an organization.

![Organization member marked as deactivated](/images/account-deletion-deactivated-label.png)

## Cancel the deletion

1. Sign in the way you usually do: with your password, a social account, or SSO.
1. Select **Cancel deletion**.

   ![Sign-in page with the Cancel deletion button](/images/account-deletion-cancel.png)

1. Sign in again. Your account and personal access tokens work as before.

You cannot reset your password while the account is deactivated. If you forgot it, contact
your CVAT administrator or, for CVAT Online, use the [support form][support-form].

## If your account was not deleted

CVAT checks again for [anything that blocks the deletion](#what-can-block-the-deletion)
before it deletes the account. If it finds something, the account stays deactivated,
and you get the email **Your CVAT account was not deleted** with the reasons.

- If you do nothing, the account is deleted once none of the reasons apply.
- To resolve them yourself, sign in, select **Cancel deletion**, and sign in again.
  After you resolve them, request the deletion again.

## Change the cooldown period

{{< product-badge "community,enterprise" >}}

Administrators of a self-hosted CVAT can change the cooldown period with the
`CVAT_ACCOUNT_DELETION_COOLDOWN_DAYS` environment variable of the CVAT server. The default is `14`.

For example, to set it to 30 days with Docker Compose, add this to `docker-compose.override.yml`
and restart CVAT:

```yaml
services:
  cvat_server:
    environment:
      CVAT_ACCOUNT_DELETION_COOLDOWN_DAYS: 30
```

The new value applies only to deletions requested after the change.

[support-form]: https://youtrack.cvat.ai/form/447d9c98-ab4b-466e-bf9d-004f01b22f73
