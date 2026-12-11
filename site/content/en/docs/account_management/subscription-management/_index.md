---
title: 'Subscription management'
linkTitle: 'Subscription management'
weight: 4
description: 'How to manage your subscription'
aliases:
  - /docs/enterprise/subscription-management/
products:
  - online
---

This article provides tips on how to effectively manage your
CVAT Online subscriptions, including tracking expenses and canceling
unnecessary subscriptions, to optimize your finances and save time.

Whether you're a business owner or an individual,
you'll learn how to take control of your subscriptions and manage them.

See:

- [Available paid plans](#available-paid-plans)
  - [Monthly plans](#monthly-plans)
  - [Annual plans](#annual-plans)
- [Manage billing information](#manage-billing-information)
- [Billing](#billing)
  - [How to add VAT/tax and other information to the CVAT Online invoice before the first payment?](#how-to-add-vattax-and-other-information-to-the-cvat-online-invoice-before-the-first-payment)
  - [How to update VAT/tax information and other details for upcoming invoices from CVAT Online?](#how-to-update-vattax-information-and-other-details-for-upcoming-invoices-from-cvat-online)
  - [Can a paid invoice be modified?](#can-a-paid-invoice-be-modified)
  - [How can I get a quote before I subscribe? How to add a PO number to my invoices?](#how-can-i-get-a-quote-before-i-subscribe-how-to-add-a-po-number-to-my-invoices)
  - [Can you sign an agreement before I subscribe?](#can-you-sign-an-agreement-before-i-subscribe)
  - [Can you handle a bank transfer with 30-day payment terms?](#can-you-handle-a-bank-transfer-with-30-day-payment-terms)
  - [Where can I find my invoices?](#where-can-i-find-my-invoices)
  - [I am a student, can I have a discount or free access?](#i-am-a-student-can-i-have-a-discount-or-free-access)
- [Payment methods](#payment-methods)
  - [Paying with bank transfer](#paying-with-bank-transfer)
  - [How to change the payment method?](#how-to-change-the-payment-method)
- [Adding and removing team members](#adding-and-removing-team-members)
- [Transfer organization ownership](#transfer-organization-ownership)
- [Change plan](#change-plan)
  - [How to change the plan from Solo to Team?](#how-to-change-the-plan-from-solo-to-team)
  - [How to switch from a monthly subscription to an annual one?](#how-to-switch-from-a-monthly-subscription-to-an-annual-one)
- [Can I subscribe to several plans?](#can-i-subscribe-to-several-plans)
- [Cancel plan](#cancel-plan)
  - [What will happen to my data?](#what-will-happen-to-my-data)
  - [How to cancel any plan?](#how-to-cancel-any-plan)
  - [How can I get a refund?](#how-can-i-get-a-refund)
- [Plan renewal](#plan-renewal)
- [Plan expiration](plan-expiration/)
- [Subscription management video tutorial](#subscription-management-video-tutorial)

## Available paid plans

This section outlines the paid plans available on CVAT Online.

### Monthly plans

| Name | Description |
| ---- | ----------- |
| **Solo** | Solo is for personal use. For a fixed monthly price, it lifts the Free plan limits in your personal workspace.<br><br>**Note:** You can create an organization with up to two members to try out collaboration. Free plan limits still apply in that organization. |
| **Team** | Team is for collaboration. It lifts the Free plan limits in your organization workspace. The monthly price depends on how many seats you purchase.<br><br>**Note:** The organization owner also needs a seat. For example, an owner and two annotators need three seats. |

### Annual plans

Both Solo and Team offer [annual billing](https://www.cvat.ai/post/cvat-annual-plans).
You get the same features and can save up to 30% compared with paying monthly for a year.

Already on a monthly plan? [Switch to annual billing](#how-to-switch-from-a-monthly-subscription-to-an-annual-one).

## Manage billing information

On the Stripe billing page, you can update your billing details (email, name, address, phone number
and tax ID), manage payment methods and download invoices.

Open the account menu next to your username in the upper-right corner of CVAT Online.

- **If you have an active paid plan**, select **Manage Solo plan** or **Manage Team plan**.
  You can also update or cancel your plan there.
- **If you have no active paid plan**, select **Upgrade to Solo** or **Upgrade to Team**.
  Under **Billing details and invoices**, click **Manage billing**. This option is also available
  if your subscription has expired or you have canceled it.

  ![Manage billing](/images/manage-billing.png)

{{% alert title="Note" color="primary" %}}
In an organization, only the organization owner can open the Stripe billing page.
{{% /alert %}}

## Billing

This section answers common questions about invoices, taxes, quotes and payment terms.
For plan details, see [CVAT Online pricing](https://www.cvat.ai/pricing/cvat-online).

### How to add VAT/tax and other information to the CVAT Online invoice before the first payment?

To ensure VAT (tax) information and other relevant details are included on your
CVAT Online invoices,
it's important to add this information before making the first payment.

Here’s how you can do it:

1. Sign up for a CVAT Online account and log in.
2. (Optional) If you add the VAT/tax number to the organization,
   first create an {{< ilink "/docs/account_management/organization" "organization" >}} and
   switch to an **Organization** account.
3. Open the account menu next to your username and select **Upgrade to Solo** or **Upgrade to Team**.
4. Switch on the **I would like the invoice to include additional
   data (address, phone number, VAT information)** toggle, select the
   best payment period for you, and click **Get Started**.

![Stripe Link](/images/add-invoice.png)

5. Enter your billing details at checkout as shown below.

![Stripe Link](/images/add-vat.png)

- Phone number **(1)**.
- **Billing Address**: Enter the billing address you want to appear on the invoice
     in the address field **(2)**.
- **VAT Information** and **Business Name**: Select the checkbox **I am purchasing as a business** and enter
  your VAT and business name information **(3)**.

6. Select checkbox **I agree to refund policy** **(4)**.

   {{% alert title="Note" color="primary" %}}
   Please read the **Refund policy** before selecting the checkbox.
   {{% /alert %}}

7. Click **Pay & Subscribe**.

The billing details you enter appear on the Stripe billing page and on your invoice.

![Stripe Payment Info](/images/sm-profile-upd-inf.png)

By following these steps, you can seamlessly add VAT and other crucial information to your
invoices, making your financial transactions with CVAT Online transparent and compliant.

### How to update VAT/tax information and other details for upcoming invoices from CVAT Online?

Open the [Stripe billing page](#manage-billing-information) and select **Billing Information** > **Update Information**.
You can change the company name, billing address, tax ID or billing email for future invoices.
Your billing email can be different from the email you use to sign in to CVAT.
If a field is unavailable or you need to add a recipient,
[contact CVAT Support][support-form].

![Stripe Payment Info](/images/sm-profile-upd-inf-2.png)

### Can a paid invoice be modified?

Once an invoice has been paid, it is not possible to modify it. This restriction is due to the
limitations of the payment processing platform used, which in the case of CVAT Online,
is [Stripe](https://stripe.com/).

Stripe's policy dictates that revisions to an invoice can only be made before payment.
For more comprehensive information on this policy, please refer to Stripe's official documentation
on [invoice edits](https://docs.stripe.com/invoicing/invoice-edits#:~:text=Stripe%20lets%20you%20revise%20a,Edit%20the%20invoice%20description.)
at their website.

### How can I get a quote before I subscribe? How to add a PO number to my invoices?

You can request a quote for payment by bank transfer for any CVAT Online subscription of **six months or longer**.

To request a quote, use the [support form][support-form]. Include the plan, number of seats,
subscription term and any PO number you need on the invoice.

### Can you sign an agreement before I subscribe?

For a CVAT Online procurement agreement or vendor approval, [contact CVAT Support][support-form].
For CVAT Enterprise pricing or contract terms, [contact sales](https://www.cvat.ai/sales#enterprise).

### Can you handle a bank transfer with 30-day payment terms?

Yes. The same [minimum subscription term](#how-can-i-get-a-quote-before-i-subscribe-how-to-add-a-po-number-to-my-invoices)
applies.
[Contact CVAT Support][support-form] to arrange a bank transfer with 30-day payment terms.

### Where can I find my invoices?

In your personal workspace for Solo or your organization for Team, open the
[Stripe billing page](#manage-billing-information). You can still open it after your subscription ends.
Under **Invoice History**, select the invoice for the billing period you need.
Monthly subscriptions have a separate invoice for each month. These invoices cannot be combined into an annual invoice.

![Invoice History on the Stripe billing page](/images/show-invoice.png)

Invoices go to the billing email, which defaults to the account owner's email. You can
[change the recipient for future invoices](#how-to-update-vattax-information-and-other-details-for-upcoming-invoices-from-cvat-online).

If an invoice or receipt is missing, use the [support form][support-form].
Include the billing period and the account or organization associated with the invoice.

### I am a student, can I have a discount or free access?

To apply for a student discount, provide the following information:

- A copy of your valid student ID or any document confirming your university affiliation.
- Your university advisor's contact details.
- The name and contact information of the dean of your faculty.
- A brief outline of your project. This helps the CVAT team explore a joint marketing statement
  about how you use CVAT Online for your project.
- Optionally, a positive LinkedIn post about your experience with CVAT Online that tags @CVAT.ai.

Submit your application through the [support form][support-form]. If the CVAT team approves it,
you'll receive a 50% discount for one year.

## Payment methods

This section describes how to change or add payment methods.

### Paying with bank transfer

{{% alert title="Note" color="primary" %}}
The **US Bank Transfer** option at checkout is available only for US banks.
For international transfers, see [Can I pay by SWIFT transfer?](#can-i-pay-by-swift-transfer).
{{% /alert %}}

1. In the account menu, select **Upgrade to Solo** or **Upgrade to Team**, then click **Get started**.
2. Click **US Bank Transfer**.
3. Upon successful completion of the payment, you will receive a receipt via email.

{{% alert title="Note" color="primary" %}}
The completion of the payment process may take up to three banking days.
{{% /alert %}}

![Bank Transfer Payment](/images/bank_transfer_payment.png)

#### Can I pay by SWIFT transfer?

Yes. The CVAT team can arrange a SWIFT transfer for a subscription of six months or longer.
To request one, use the
[support form][support-form]. Include your billing details, plan, number of seats and subscription term.
The CVAT team will review your order and send you the payment details.

### How to change the payment method?

Open the [Stripe billing page](#manage-billing-information) and click **Add payment method**.

![Payment team](/images/update_payment_team.png)

## Adding and removing team members

{{% alert title="Note" color="primary" %}}
**Solo plan** is **for personal use only**, you cannot add or remove team members.
{{% /alert %}}

The Team plan bills you for the seats in your subscription. Adding or removing someone in your
{{< ilink "/docs/account_management/organization" "organization" >}} does not change that quantity.
To buy more seats or reduce the number you pay for, open **Manage Team plan** and select **Update quantity**.
If your organization is at or above its seat limit, free up a seat or buy more seats before inviting another member.

![Add members](/images/change_members_number_team.gif)

If you add seats during a billing period, you pay for the added seats for the remainder of that period.
If you remove seats, Stripe credits the unused time toward your next payment. This does not trigger a cash refund.
Your next full billing period uses the new seat count.

## Transfer organization ownership

The owner of an organization can hand it over to a maintainer, see
{{< ilink "/docs/account_management/organization#transfer-organization-ownership" "Transfer organization ownership" >}}.

The subscription belongs to the organization, so it moves with it:
the plan, the seats, and paid access stay as they are.
The new owner manages the subscription and the billing information from then on.
The previous owner loses access to the Stripe billing page.

The billing details do not change: the saved payment method, the billing email,
the company and tax details, and the invoice history stay as they were.
With a paid plan, the saved payment method keeps being charged, including for unpaid invoices,
until someone replaces it.
This also applies to an organization that has never paid but already has billing details,
for example, a billing email or a saved card.

Before transferring, in the **Transfer ownership** dialog click **Manage billing**
(or open the Stripe billing page as described in [Manage billing information](#manage-billing-information)) and:

- replace or remove the card if it should no longer be charged;
- update the billing email and company details if they are yours;
  otherwise invoices keep going to the previous address;
- download the invoices you need.

After the transfer, the new owner can open the Stripe billing page and change these details at any time.

## Change plan

### How to change the plan from Solo to Team?

The procedure is the same for both **Solo** and **Team** plans.

If for some reason you want to change your plan, you need to:

1. Unsubscribe from the previous plan.
2. If you need a refund, request it through the [support form][support-form].
3. Subscribe to a new plan.

### How to switch from a monthly subscription to an annual one?

1. Open the account menu next to your username.
2. Select **Manage Solo plan** or **Manage Team plan**.
3. On the Stripe billing page, click **Update Plan**.

![Stripe Update Plan](/images/switch-to-annual.png)

4. Choose **Yearly** and then click **Continue**.

![Stripe Yearly Plan](/images/yearly-plan.png)

For Team, **Quantity** is the number of seats you are buying for the year.
If you switch partway through a paid month, Stripe credits the unused part of that month
toward the annual charge. Your new billing year starts on the day you switch.

## Can I subscribe to several plans?

Paid plans are not mutually exclusive.
You can have several active subscriptions,
for example, the **Solo** plan and several **Team**
plans for different organizations.

## Cancel plan

This section describes how to cancel your CVAT subscription
and what will happen to your data.

### What will happen to my data?

When your paid access ends, Free plan limits apply to the affected workspace.
Depending on your usage, some actions on existing resources may also be restricted.
You can still create task and project backups to keep a copy of your work.

For details about restrictions, recovery, and data retention, see
{{< ilink "/docs/account_management/subscription-management/plan-expiration" "Plan expiration" >}}.

### How to cancel any plan?

Open the account menu next to your username and select **Manage Solo plan** or **Manage Team plan**.
On the Stripe billing page, click **Cancel plan**.

Please fill out the feedback form to help the CVAT team improve the platform.

![Cancel pro](/images/cancel-plan.png)

### How can I get a refund?

Check the [refund policy](https://www.cvat.ai/refund-policy) to see whether you are eligible.

1. Cancel the subscription before asking for a refund.
2. Open the [support form][support-form] or select **Support** in CVAT Online.
3. Briefly explain why you are requesting a refund and include the following:
   - Your most recent invoice.
   - The username and email address you used to register for CVAT Online.

The CVAT team will review your request and contact you if it needs more information.
If the team approves your request, the refund will be issued to your original payment method
[within 5–10 business days](https://docs.stripe.com/refunds#tracing-refunds).

## Plan renewal

Open the account menu next to your username and select **Manage Solo plan** or **Manage Team plan**.
On the Stripe billing page, click **Renew plan**.

## Subscription management video tutorial

<iframe width="560" height="315" src="https://www.youtube.com/embed/AMPtbmqZKNY?si=2TLhdytDIlSJ3Fwd" title="YouTube video player" frameborder="0" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowfullscreen></iframe>

[support-form]: https://youtrack.cvat.ai/form/447d9c98-ab4b-466e-bf9d-004f01b22f73
