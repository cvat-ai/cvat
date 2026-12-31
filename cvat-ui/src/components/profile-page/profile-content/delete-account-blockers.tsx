// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import Paragraph from 'antd/lib/typography/Paragraph';
import Text from 'antd/lib/typography/Text';
import Title from 'antd/lib/typography/Title';
import { ExportOutlined } from '@ant-design/icons';

import config from 'config';
import { SerializedUserDeletionBlockers } from 'cvat-core-wrapper';
import { formatDeletionDate } from 'utils/account-deletion';

interface Props {
    blockers: SerializedUserDeletionBlockers;
}

interface BlockerRow {
    organizationSlug: string | null;
    details: string | null;
}

interface BlockerListProps {
    className: string;
    title: string;
    path: string;
    rows: BlockerRow[];
    children: React.ReactNode;
}

function selectWorkspace(organizationSlug: string | null): void {
    if (organizationSlug === null) {
        localStorage.removeItem('currentOrganization');
    } else {
        localStorage.setItem('currentOrganization', organizationSlug);
    }
}

function formatPaidUntil(paidUntil: string | null): string | null {
    return paidUntil && `paid until ${formatDeletionDate(paidUntil)}`;
}

function ExternalLink({ href, children }: Readonly<{ href: string; children: string }>): JSX.Element {
    return (
        <a href={href} target='_blank' rel='noopener noreferrer'>
            {children}
            {' '}
            <ExportOutlined />
        </a>
    );
}

function BlockerList(props: Readonly<BlockerListProps>): JSX.Element | null {
    const {
        className, title, path, rows, children,
    } = props;

    if (!rows.length) {
        return null;
    }

    return (
        <section className={`cvat-delete-account-blockers ${className}`}>
            <Title level={5}>{`${title} (${rows.length})`}</Title>
            {children}
            <ul>
                {rows.map(({ organizationSlug, details }) => (
                    <li key={organizationSlug} className='cvat-delete-account-blocker'>
                        {/* the page must be reloaded to apply another workspace, so it is not a router link */}
                        <a href={path} onClick={() => selectWorkspace(organizationSlug)}>
                            {organizationSlug ?? 'Personal workspace'}
                        </a>
                        <Text type='secondary'>{details}</Text>
                    </li>
                ))}
            </ul>
        </section>
    );
}

function DeleteAccountBlockers({ blockers }: Readonly<Props>): JSX.Element {
    const {
        org_has_members: organizations = [],
        org_paid_plan: organizationPlans = [],
        user_paid_plan: userPlans = [],
    } = blockers;

    return (
        <>
            <Paragraph>
                Your account still owns what is listed below. You can delete it when nothing is left on this list.
            </Paragraph>
            <BlockerList
                className='cvat-delete-account-organizations'
                title='Organizations you own with other members'
                path='/organization'
                rows={organizations.map(({ organization_slug: organizationSlug, members_count: membersCount }) => ({
                    organizationSlug,
                    details: `${membersCount} other ${membersCount === 1 ? 'member' : 'members'}`,
                }))}
            >
                <Paragraph type='secondary'>
                    Transfer each one to a maintainer, or remove its other members and pending invitations,
                    so it is deleted with your account.
                    {' '}
                    <ExternalLink href={config.TRANSFER_ORGANIZATION_GUIDE_URL}>How to transfer ownership</ExternalLink>
                </Paragraph>
            </BlockerList>
            <BlockerList
                className='cvat-delete-account-subscriptions'
                title='Paid subscriptions'
                path='/subscription'
                rows={[
                    ...organizationPlans.map(({ organization_slug: organizationSlug, paid_until: paidUntil }) => ({
                        organizationSlug,
                        details: formatPaidUntil(paidUntil),
                    })),
                    ...userPlans.map(({ paid_until: paidUntil }) => ({
                        organizationSlug: null,
                        details: formatPaidUntil(paidUntil),
                    })),
                ]}
            >
                <Paragraph type='secondary'>
                    Cancel each plan and come back after its paid period ends.
                    If you have already cancelled, you only need to wait.
                    {' '}
                    <ExternalLink href={config.CANCEL_PLAN_GUIDE_URL}>How to cancel a plan</ExternalLink>
                </Paragraph>
                <Paragraph type='secondary'>
                    Can&apos;t wait?
                    {' '}
                    <ExternalLink href={config.SUPPORT_FORM_URL}>Contact support</ExternalLink>
                    {' '}
                    to end the plan sooner.
                </Paragraph>
            </BlockerList>
        </>
    );
}

export default React.memo(DeleteAccountBlockers);
