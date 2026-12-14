// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

// PROTOTYPE: account deletion with a cooldown

import React, { useEffect, useState } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import dayjs from 'dayjs';
import { ExportOutlined } from '@ant-design/icons';
import Modal from 'antd/lib/modal';
import Button from 'antd/lib/button';
import Form from 'antd/lib/form';
import Input from 'antd/lib/input';
import List from 'antd/lib/list';
import Timeline from 'antd/lib/timeline';
import Typography from 'antd/lib/typography';
import notification from 'antd/lib/notification';

import { CombinedState } from 'reducers';
import { logoutAsync } from 'actions/auth-actions';
import { usePlugins } from 'utils/hooks';
import {
    CancelledPlan, DeletionBlocker, DeletionBlockedError, getCancelledPlans, openInOrganization, requestDeletion,
    useCooldownDays,
} from './api';
import './styles.scss';

interface Props {
    onClose: () => void;
}

const TRANSFER_OWNERSHIP_GUIDE_URL =
    'https://docs.cvat.ai/docs/account_management/organization/#transfer-organization-ownership';
const CANCEL_PLAN_GUIDE_URL =
    'https://docs.cvat.ai/docs/account_management/subscription-management/#cancel-plan';

// The server sends at most one blocker per organization. Its messages are written for admins
// and logs; the UI words its own by code and shows one list per kind of blocker.
interface BlockerRow {
    key: string;
    slug: string | null; // null: the personal workspace
    name: string;
    detail: string | null;
}

interface BlockerSection {
    key: 'organizations' | 'subscriptions' | 'other';
    title: string;
    hint: string;
    guide: { url: string; text: string } | null;
    path: string | null; // the page a row's link opens in its organization
    rows: BlockerRow[];
}

function plural(count: number, noun: string): string {
    return `${count} ${noun}${count === 1 ? '' : 's'}`;
}

function toSections(blockers: DeletionBlocker[]): BlockerSection[] {
    const sections: BlockerSection[] = [{
        key: 'organizations',
        title: 'Organizations you own with other members',
        hint: 'Transfer each one to a maintainer, or remove its other members and pending invitations, ' +
            'so it is deleted with your account.',
        guide: { url: TRANSFER_OWNERSHIP_GUIDE_URL, text: 'How to transfer ownership' },
        path: '/organization',
        rows: [],
    }, {
        key: 'subscriptions',
        title: 'Paid subscriptions',
        hint: 'Cancel each plan, or transfer its organization to a maintainer.',
        guide: { url: CANCEL_PLAN_GUIDE_URL, text: 'How to cancel a plan' },
        path: '/subscription',
        rows: [],
    }, {
        key: 'other',
        title: 'Other reasons',
        hint: 'Resolve these too.',
        guide: null,
        path: null,
        rows: [],
    }];
    const [organizations, subscriptions, other] = sections;

    blockers.forEach((blocker, index) => {
        const org = blocker.organization;
        const key = org ? `org-${org.id}` : `${blocker.code}-${index}`;
        if (blocker.code === 'org_has_members' && org) {
            const count = blocker.members_count ?? 0;
            organizations.rows.push({
                key, slug: org.slug, name: org.slug, detail: count ? plural(count, 'other member') : null,
            });
        } else if (blocker.code === 'org_paid_plan' && org) {
            subscriptions.rows.push({
                key, slug: org.slug, name: org.slug, detail: null,
            });
        } else if (blocker.code === 'user_paid_plan') {
            subscriptions.rows.push({
                key, slug: null, name: 'Personal workspace', detail: null,
            });
        } else {
            other.rows.push({
                key, slug: null, name: blocker.message, detail: null,
            });
        }
    });
    return sections.filter((section) => section.rows.length > 0);
}

function BlockedContent({ blockers }: Readonly<{ blockers: DeletionBlocker[] }>): JSX.Element {
    return (
        <div className='cvat-delete-account-blocked'>
            <Typography.Paragraph>
                Nobody could manage what is listed below after your account is deleted.
                Resolve everything, then delete your account again.
            </Typography.Paragraph>
            {toSections(blockers).map((section) => (
                <div
                    key={section.key}
                    className={`cvat-delete-account-blockers cvat-delete-account-blockers-${section.key}`}
                >
                    <Typography.Title level={5}>{`${section.title} (${section.rows.length})`}</Typography.Title>
                    <Typography.Paragraph type='secondary'>
                        {section.hint}
                        {section.guide && (
                            <>
                                {' '}
                                <Typography.Link href={section.guide.url} target='_blank' rel='noopener noreferrer'>
                                    {section.guide.text}
                                    {' '}
                                    <ExportOutlined />
                                </Typography.Link>
                            </>
                        )}
                    </Typography.Paragraph>
                    <List
                        size='small'
                        bordered
                        className='cvat-delete-account-blockers-list'
                        dataSource={section.rows}
                        renderItem={(row) => (
                            <List.Item key={row.key}>
                                {section.path ? (
                                    <Typography.Link onClick={() => openInOrganization(row.slug, section.path!)}>
                                        {row.name}
                                    </Typography.Link>
                                ) : <Typography.Text>{row.name}</Typography.Text>}
                                {row.detail && <Typography.Text type='secondary'>{row.detail}</Typography.Text>}
                            </List.Item>
                        )}
                    />
                </div>
            ))}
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
    const plugins = usePlugins((state: CombinedState) => state.plugins.components.accountDeletionDialog.items);

    useEffect(() => {
        getCancelledPlans(username).then(setCancelledPlans);
    }, [username]);

    return (
        <div className='cvat-delete-account-ready'>
            {/* what happens, in date order */}
            <Timeline
                className='cvat-delete-account-timeline'
                items={[{
                    children: (
                        <>
                            <Typography.Text strong>Right away</Typography.Text>
                            <div>Your account is deactivated. You, your API tokens and your scripts lose access.</div>
                            {cancelledPlans.length > 0 && (
                                <div className='cvat-delete-account-cancelled-plan'>
                                    {cancelledPlans.map(({ organization, paidUntil }) => {
                                        const until = dayjs(paidUntil).format('D MMMM YYYY');
                                        const plan = organization ?
                                            `The paid plan of the organization '${organization}'` : 'Your paid plan';
                                        return `${plan} runs until ${until}. `;
                                    }).join('')}
                                    {'You can\'t use the remaining time, and it isn\'t refunded.'}
                                </div>
                            )}
                        </>
                    ),
                }, {
                    children: (
                        <>
                            <Typography.Text strong>{`Until ${date}`}</Typography.Text>
                            <div>Changed your mind? Sign in and select &quot;Cancel deletion&quot;.</div>
                        </>
                    ),
                }, {
                    children: (
                        <>
                            <Typography.Text strong>{`On ${date}`}</Typography.Text>
                            <ul>
                                <li>Your account and personal data are deleted.</li>
                                <li>
                                    Projects, tasks and cloud storages in your personal workspace, and organizations
                                    where you are the only member, are deleted with their data. This cannot be undone.
                                </li>
                                <li>What you created in organizations shared with other people stays there.</li>
                            </ul>
                        </>
                    ),
                }]}
            />
            {/* e.g. an optional question to the user, above the confirmation */}
            {[...plugins].sort((x, y) => x.weight - y.weight).map(({ component: Component }, index) => (
                <Component key={index} />
            ))}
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
    const onScheduledCallbacks = useSelector(
        (state: CombinedState) => state.plugins.callbacks.accountDeletion.onScheduled,
    );
    const blocked = blockers.length > 0;

    // No request on open: DELETE is sent on confirm, and a refusal brings the reasons
    const onSubmit = (): void => {
        setSubmitting(true);
        requestDeletion().then(({ scheduled_for: scheduledFor }) => {
            onScheduledCallbacks.forEach((callback) => callback(scheduledFor));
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
