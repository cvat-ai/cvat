// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

// PROTOTYPE: account deletion with a cooldown

import { useSelector } from 'react-redux';

import { getCore } from 'cvat-core-wrapper';
import { CombinedState } from 'reducers';

const core = getCore();

export interface DeletionBlocker {
    code: 'user_paid_plan' | 'org_paid_plan' | 'org_has_members' | 'other';
    message: string;
    organization: { id: number; slug: string; name: string } | null;
    members_count?: number;
}

export interface ScheduledDeletion {
    requested_at: string;
    scheduled_for: string;
}

export class DeletionBlockedError extends Error {
    public readonly blockers: DeletionBlocker[];

    constructor(blockers: DeletionBlocker[]) {
        super('The account can\'t be deleted yet.');
        this.blockers = blockers;
    }
}

const URL = '/api/account-deletion';
// the deletion state is per user, never per organization
const params = { org: undefined };

export type DeletionReason = 'no_longer_needed' | 'switching_tool' | 'too_expensive' | 'missing_features' |
'hard_to_use' | 'duplicate_account' | 'other';

// Optional: why the user leaves
export interface DeletionFeedback {
    reasons: DeletionReason[];
    comment: string;
}

// Deactivates the account and schedules its deletion; the server also ends the session.
// A refusal (409) is thrown as DeletionBlockedError with the reasons.
export async function requestDeletion(feedback: DeletionFeedback): Promise<ScheduledDeletion> {
    // validateStatus: keep the 409 body, which core's ServerError would drop
    const response = await core.server.request(URL, {
        method: 'DELETE',
        params,
        data: feedback,
        validateStatus: (code: number) => code < 400 || code === 409,
    }) as { status: number; data: ScheduledDeletion & { blockers?: DeletionBlocker[] } };

    if (response.status === 409) {
        throw new DeletionBlockedError(response.data.blockers ?? []);
    }

    return response.data;
}

// Cancels the deletion with the ticket from the sign-in response; the server signs the user in.
// loggedIn is false when the email still needs verification.
export async function cancelDeletion(ticket: string): Promise<{ loggedIn: boolean }> {
    const response = await core.server.request(`${URL}/cancel`, {
        method: 'POST', params, data: { ticket },
    }) as { data: { logged_in: boolean } };
    return { loggedIn: response.data.logged_in };
}

// A plan from the SaaS limit manager (GET /api/limits/current)
interface PersonalLimit {
    type: 'default' | 'paid' | 'custom';
    access_until_date: string | null;
    subscription_canceled_at: string | null;
    expired: boolean;
}

export interface CancelledPlan {
    organization: string | null; // slug; null for the personal plan
    paidUntil: string;
}

async function getCancelledPlan(org: string | undefined): Promise<CancelledPlan | null> {
    const response = await core.server.request('/api/limits/current', { method: 'GET', params: { org } });
    const limit = (response as { data: PersonalLimit }).data;
    if (limit.type === 'paid' && !limit.expired && limit.subscription_canceled_at && limit.access_until_date) {
        return { organization: org ?? null, paidUntil: limit.access_until_date };
    }
    return null;
}

// Cancelled paid plans that are still paid: the personal one and those of organizations the user owns.
// A plan that still renews blocks the deletion, so the dialog never needs to talk about it.
export async function getCancelledPlans(username: string): Promise<CancelledPlan[]> {
    try {
        const response = await core.server.request('/api/organizations', {
            method: 'GET',
            params: {
                org: undefined,
                page_size: 100,
                filter: JSON.stringify({ '==': [{ var: 'owner' }, username] }),
            },
        });
        const slugs = (response as { data: { results: { slug: string }[] } }).data.results.map((org) => org.slug);
        const plans = await Promise.all([undefined, ...slugs].map(getCancelledPlan));
        return plans.filter((plan): plan is CancelledPlan => plan !== null);
    } catch {
        // no limit manager on this server: nothing to say
        return [];
    }
}

// Switch to an organization and open one of its pages: a full reload, like the header does
export function openInOrganization(slug: string | null, path: string): void {
    if (slug) {
        localStorage.setItem('currentOrganization', slug);
    } else {
        localStorage.removeItem('currentOrganization');
    }
    window.location.assign(path);
}

// From GET /api/server/configuration. null: the server has no account deletion (the feature is off).
export function useCooldownDays(): number | null {
    return useSelector(
        (state: CombinedState) => state.about.configuration.account_deletion?.cooldown_days ?? null,
    );
}
