// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import './styles.scss';
import React, { useState } from 'react';
import { useDispatch } from 'react-redux';
import Button from 'antd/lib/button';
import Card from 'antd/lib/card';
import Layout from 'antd/lib/layout';
import notification from 'antd/lib/notification';
import Paragraph from 'antd/lib/typography/Paragraph';
import Text from 'antd/lib/typography/Text';
import Title from 'antd/lib/typography/Title';
import { ClockCircleOutlined } from '@ant-design/icons';

import { authActions, cancelAccountDeletionAsync } from 'actions/auth-actions';
import { PendingAccountDeletion } from 'reducers';
import { formatDeletionDate } from 'utils/account-deletion';
import dayjs from 'utils/dayjs-wrapper';
import { ensureError } from 'utils/error-handling';
import { ThunkDispatch } from 'utils/redux';

interface Props {
    pendingDeletion: PendingAccountDeletion;
}

function PendingDeletion({ pendingDeletion }: Readonly<Props>): JSX.Element {
    const { username, deletionDate, ticket } = pendingDeletion;
    const dispatch = useDispatch<ThunkDispatch>();
    const [cancelling, setCancelling] = useState(false);
    const [cancelError, setCancelError] = useState<Error | null>(null);
    const formattedDate = formatDeletionDate(deletionDate);

    const returnToSignIn = (): void => {
        dispatch(authActions.hidePendingAccountDeletion());
    };

    const onCancelDeletion = async (): Promise<void> => {
        setCancelling(true);
        // the notification that the account is scheduled for deletion is shown until it is closed
        notification.destroy();
        try {
            await dispatch(cancelAccountDeletionAsync(ticket));
        } catch (error) {
            setCancelError(ensureError(error));
            setCancelling(false);
        }
    };

    if (cancelError) {
        return (
            <Layout className='cvat-pending-deletion-page'>
                <Card className='cvat-pending-deletion-failed'>
                    <Title level={3}>Could not cancel the deletion</Title>
                    <Paragraph type='secondary'>{cancelError.message}</Paragraph>
                    <Button type='link' className='cvat-pending-deletion-sign-in-button' onClick={returnToSignIn}>
                        Sign in again
                    </Button>
                </Card>
            </Layout>
        );
    }

    return (
        <Layout className='cvat-pending-deletion-page'>
            <Card className='cvat-pending-deletion'>
                <ClockCircleOutlined className='cvat-pending-deletion-icon' />
                <Title level={3}>Your account is scheduled for deletion</Title>
                {dayjs().isAfter(deletionDate, 'day') ? (
                    <Paragraph>
                        {`The time to cancel ended on ${formattedDate}, but your account has not been deleted yet. ` +
                            'You can still cancel.'}
                    </Paragraph>
                ) : (
                    <>
                        <Paragraph>
                            {'The account '}
                            <Text strong>{username}</Text>
                            {' and its data will be deleted after '}
                            <Text strong>{`${formattedDate}.`}</Text>
                        </Paragraph>
                        <Paragraph type='secondary'>
                            Until then the account is deactivated: you cannot open projects, tasks or jobs,
                            and your API tokens do not work. Cancel the deletion to get everything back as it was.
                        </Paragraph>
                    </>
                )}
                <Button
                    type='primary'
                    className='cvat-pending-deletion-cancel-button'
                    loading={cancelling}
                    onClick={onCancelDeletion}
                >
                    Cancel deletion
                </Button>
                <Button className='cvat-pending-deletion-leave-button' disabled={cancelling} onClick={returnToSignIn}>
                    Leave
                </Button>
            </Card>
        </Layout>
    );
}

export default React.memo(PendingDeletion);
