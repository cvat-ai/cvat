// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

// PROTOTYPE: account deletion with a cooldown

import React, { useEffect, useState } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import dayjs from 'dayjs';
import Modal from 'antd/lib/modal';
import Alert from 'antd/lib/alert';
import Button from 'antd/lib/button';
import Form from 'antd/lib/form';
import Input from 'antd/lib/input';
import Space from 'antd/lib/space';
import Typography from 'antd/lib/typography';
import notification from 'antd/lib/notification';

import { CombinedState } from 'reducers';
import { logoutAsync } from 'actions/auth-actions';
import {
    CancelledPlan, DeletionBlocker, DeletionBlockedError, getCancelledPlans, openInOrganization, requestDeletion,
    useCooldownDays,
} from './api';
import './styles.scss';

interface Props {
    onClose: () => void;
}

// One row per organization (the server already sends at most one blocker per organization).
// The server's messages are written for admins and logs; the UI words its own by code.
interface BlockerGroup {
    key: string;
    organization: DeletionBlocker['organization'];
    codes: Set<DeletionBlocker['code']>;
    membersCount: number;
    messages: string[];
}

function groupBlockers(blockers: DeletionBlocker[]): BlockerGroup[] {
    const groups = new Map<string, BlockerGroup>();
    for (const blocker of blockers) {
        const key = blocker.organization ? `org-${blocker.organization.id}` : `${blocker.code}-${groups.size}`;
        const group = groups.get(key) ?? {
            key, organization: blocker.organization, codes: new Set(), membersCount: 0, messages: [],
        };
        group.codes.add(blocker.code);
        group.membersCount = Math.max(group.membersCount, blocker.members_count ?? 0);
        group.messages.push(blocker.message);
        groups.set(key, group);
    }
    return [...groups.values()];
}

function describeGroup(group: BlockerGroup): { title: string; hint: string | null } {
    const slug = group.organization?.slug;
    const members = `${group.membersCount} other member${group.membersCount === 1 ? '' : 's'}`;
    const paid = group.codes.has('org_paid_plan');
    const shared = group.codes.has('org_has_members');

    if (paid) {
        return {
            title: `The organization '${slug}' has a paid subscription.`,
            hint: 'Cancel the subscription or transfer the organization to a maintainer.',
        };
    }
    if (shared) {
        return {
            title: `You own the organization '${slug}', which has ${members}.`,
            hint: 'Transfer it to a maintainer, or remove the other members and pending invitations so it is ' +
                'deleted with your account.',
        };
    }
    if (group.codes.has('user_paid_plan')) {
        return {
            title: 'You have a paid subscription.',
            hint: 'Cancel the subscription.',
        };
    }
    return { title: group.messages.join(' '), hint: null };
}

function GroupActions({ group }: Readonly<{ group: BlockerGroup }>): JSX.Element | null {
    const slug = group.organization?.slug ?? null;
    const transfer = (
        <Button
            size='small'
            type='primary'
            className='cvat-delete-account-blocker-transfer'
            onClick={() => openInOrganization(slug, '/organization#transfer-ownership')}
        >
            Transfer ownership
        </Button>
    );

    if (group.organization && group.codes.has('org_paid_plan')) {
        return (
            <Space>
                <Button size='small' onClick={() => openInOrganization(slug, '/subscription')}>
                    Manage subscription
                </Button>
                {transfer}
            </Space>
        );
    }
    if (group.organization) {
        return (
            <Space>
                {transfer}
                <Button size='small' onClick={() => openInOrganization(slug, '/organization')}>
                    Open organization
                </Button>
            </Space>
        );
    }
    if (group.codes.has('user_paid_plan')) {
        return (
            <Button size='small' onClick={() => openInOrganization(null, '/subscription')}>
                Manage subscription
            </Button>
        );
    }
    return null;
}

function BlockedContent({ blockers }: Readonly<{ blockers: DeletionBlocker[] }>): JSX.Element {
    return (
        <div className='cvat-delete-account-blocked'>
            <Typography.Paragraph>
                Your account is the owner of the organizations or subscriptions below. Nobody could manage
                them after your account is deleted, so resolve each one first.
            </Typography.Paragraph>
            <Space direction='vertical' style={{ width: '100%' }}>
                {groupBlockers(blockers).map((group) => {
                    const { title, hint } = describeGroup(group);
                    return (
                        <Alert
                            key={group.key}
                            type='warning'
                            showIcon
                            message={title}
                            description={(
                                <Space direction='vertical' size={8}>
                                    {hint && <Typography.Text type='secondary'>{hint}</Typography.Text>}
                                    <GroupActions group={group} />
                                </Space>
                            )}
                        />
                    );
                })}
            </Space>
        </div>
    );
}

function ReadyContent({
    username, confirmation, setConfirmation,
}: Readonly<{
    username: string;
    confirmation: string;
    setConfirmation: (value: string) => void;
}>): JSX.Element {
    const cooldownDays = useCooldownDays() ?? 0;
    const date = dayjs().add(cooldownDays, 'day').format('D MMMM YYYY');
    const [cancelledPlans, setCancelledPlans] = useState<CancelledPlan[]>([]);

    useEffect(() => {
        getCancelledPlans(username).then(setCancelledPlans);
    }, [username]);

    return (
        <div className='cvat-delete-account-ready'>
            <Typography.Title level={5}>Right away</Typography.Title>
            <Typography.Paragraph>
                Your account is deactivated. You, your API tokens and your scripts lose access.
            </Typography.Paragraph>
            {cancelledPlans.length > 0 && (
                <Typography.Paragraph className='cvat-delete-account-cancelled-plan'>
                    {cancelledPlans.map(({ organization, paidUntil }) => {
                        const until = dayjs(paidUntil).format('D MMMM YYYY');
                        return organization ?
                            `The paid plan of the organization '${organization}' runs until ${until}. ` :
                            `Your paid plan runs until ${until}. `;
                    }).join('')}
                    {'Your account is deactivated now, so you can\'t use the remaining time, and it isn\'t refunded.'}
                </Typography.Paragraph>
            )}
            <Typography.Title level={5}>{`On ${date}, unless you cancel`}</Typography.Title>
            <ul>
                <li>Your account and personal data are deleted.</li>
                <li>
                    Projects, tasks and cloud storages in your personal workspace, and organizations where you
                    are the only member, are deleted with their data. This cannot be undone.
                </li>
                <li>What you created in organizations shared with other people stays there.</li>
            </ul>
            <Typography.Title level={5}>Changed your mind?</Typography.Title>
            <Typography.Paragraph>
                {`Sign in before ${date} and select "Cancel deletion".`}
            </Typography.Paragraph>
            {/* same confirmation as the transfer-ownership dialog */}
            <Form layout='vertical'>
                <Form.Item
                    label={(
                        <Typography.Text>
                            To confirm, enter your username:
                            {' '}
                            <Typography.Text strong>{username}</Typography.Text>
                        </Typography.Text>
                    )}
                >
                    <Input
                        className='cvat-delete-account-confirmation'
                        placeholder={username}
                        value={confirmation}
                        onChange={(event: React.ChangeEvent<HTMLInputElement>) => {
                            setConfirmation(event.target.value);
                        }}
                    />
                </Form.Item>
            </Form>
        </div>
    );
}

function DeleteAccountModal({ onClose }: Readonly<Props>): JSX.Element {
    const dispatch = useDispatch();
    const username = useSelector((state: CombinedState) => state.auth.user?.username ?? '');
    const [blockers, setBlockers] = useState<DeletionBlocker[]>([]);
    const [submitting, setSubmitting] = useState(false);
    const [confirmation, setConfirmation] = useState('');
    const blocked = blockers.length > 0;

    // No request on open: DELETE is sent on confirm, and a refusal brings the reasons
    const onSubmit = (): void => {
        setSubmitting(true);
        requestDeletion().then(({ scheduled_for: scheduledFor }) => {
            // The account is inactive now and the server has ended the session
            const date = dayjs(scheduledFor).format('D MMMM YYYY');
            notification.info({
                message: 'Your account is scheduled for deletion',
                description: `It will be deleted on ${date}. To cancel the deletion, sign in before that date.`,
                duration: 0,
                className: 'cvat-notification-account-deletion-scheduled',
            });
            dispatch(logoutAsync());
        }).catch((error: Error) => {
            setSubmitting(false);
            setConfirmation('');
            if (error instanceof DeletionBlockedError) {
                setBlockers(error.blockers);
            } else {
                notification.error({ message: 'Could not delete the account', description: error.message });
            }
        });
    };

    return (
        <Modal
            open
            width={620}
            className='cvat-delete-account-modal'
            title={blocked ? 'Your account can\'t be deleted yet' : 'Delete your account?'}
            onCancel={onClose}
            destroyOnClose
            footer={blocked ? [
                <Button key='close' onClick={onClose}>Close</Button>,
            ] : [
                <Button key='cancel' onClick={onClose}>Cancel</Button>,
                <Button
                    key='delete'
                    type='primary'
                    danger
                    loading={submitting}
                    disabled={confirmation !== username}
                    className='cvat-delete-account-submit'
                    onClick={onSubmit}
                >
                    Delete account
                </Button>,
            ]}
        >
            {blocked ? <BlockedContent blockers={blockers} /> : (
                <ReadyContent
                    username={username}
                    confirmation={confirmation}
                    setConfirmation={setConfirmation}
                />
            )}
        </Modal>
    );
}

export default React.memo(DeleteAccountModal);
