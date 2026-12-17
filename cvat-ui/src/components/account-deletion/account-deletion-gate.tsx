// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

// PROTOTYPE: account deletion with a cooldown.
// Shown by the login page instead of the form, when the credentials were correct
// but the account is scheduled for deletion. No session exists at this point:
// the ticket from the sign-in response is the only way to cancel the deletion.

import React, { useState } from 'react';
import dayjs from 'dayjs';
import Button from 'antd/lib/button';
import Card from 'antd/lib/card';
import Space from 'antd/lib/space';
import Typography from 'antd/lib/typography';
import Alert from 'antd/lib/alert';
import { ClockCircleOutlined } from '@ant-design/icons';

import { PendingAccountDeletion } from 'actions/auth-actions';
import { cancelDeletion } from './api';
import './styles.scss';

interface Props {
    pendingAccountDeletion: PendingAccountDeletion;
}

function AccountDeletionGate({ pendingAccountDeletion }: Props): JSX.Element {
    const { username, scheduledFor: scheduledForISO, ticket } = pendingAccountDeletion;
    const [cancelling, setCancelling] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const onCancel = (): void => {
        setCancelling(true);
        cancelDeletion(ticket).then(({ loggedIn }) => {
            // a full reload: the app starts again with the new session
            window.location.assign(loggedIn ? '/' : '/auth/login');
        }).catch((ex: Error) => {
            setError(ex.message);
            setCancelling(false);
        });
    };

    const scheduledFor = dayjs(scheduledForISO);
    const daysLeft = Math.max(scheduledFor.diff(dayjs(), 'day'), 0);

    return (
        <div className='cvat-account-deletion-gate'>
            <Card className='cvat-account-deletion-gate-card'>
                <Space direction='vertical' size={16} style={{ width: '100%' }}>
                    <ClockCircleOutlined className='cvat-account-deletion-gate-icon' />
                    <Typography.Title level={3} style={{ margin: 0 }}>
                        Your account is scheduled for deletion
                    </Typography.Title>
                    <Typography.Paragraph style={{ fontSize: 16, margin: 0 }}>
                        {'The account '}
                        <Typography.Text strong>{username}</Typography.Text>
                        {' and its data will be deleted on '}
                        <Typography.Text strong>{scheduledFor.format('D MMMM YYYY')}</Typography.Text>
                        {` (in ${daysLeft} day${daysLeft === 1 ? '' : 's'}).`}
                    </Typography.Paragraph>
                    <Typography.Paragraph type='secondary' style={{ margin: 0 }}>
                        Until then the account is deactivated: you cannot open projects, tasks or jobs,
                        and your API tokens do not work. Cancel the deletion to get everything back as it was.
                    </Typography.Paragraph>
                    {error && (
                        <Alert
                            type='error'
                            showIcon
                            message='Could not cancel the deletion'
                            description={(
                                <>
                                    {error}
                                    {' '}
                                    <Typography.Link href='/auth/login'>Sign in again</Typography.Link>
                                </>
                            )}
                        />
                    )}
                    <Space>
                        <Button
                            type='primary'
                            size='large'
                            loading={cancelling}
                            disabled={!!error}
                            className='cvat-account-deletion-gate-cancel'
                            onClick={onCancel}
                        >
                            Cancel deletion
                        </Button>
                        {/* a full reload drops the ticket */}
                        <Button size='large' href='/auth/login' className='cvat-account-deletion-gate-leave'>
                            Leave
                        </Button>
                    </Space>
                </Space>
            </Card>
        </div>
    );
}

export default React.memo(AccountDeletionGate);
