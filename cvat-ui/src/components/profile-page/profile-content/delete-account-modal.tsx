// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useCallback, useState } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import Button from 'antd/lib/button';
import Form from 'antd/lib/form';
import Input from 'antd/lib/input';
import Modal from 'antd/lib/modal';
import Timeline from 'antd/lib/timeline';
import Text from 'antd/lib/typography/Text';

import { scheduleAccountDeletionAsync } from 'actions/auth-actions';
import { SerializedUserDeletionBlockers } from 'cvat-core-wrapper';
import { CombinedState } from 'reducers';
import { formatDeletionDate } from 'utils/account-deletion';
import dayjs from 'utils/dayjs-wrapper';
import { useIsMounted, usePlugins } from 'utils/hooks';
import { ThunkDispatch } from 'utils/redux';
import DeleteAccountBlockers from './delete-account-blockers';

interface Props {
    cooldownDays: number;
    onClose: () => void;
}

function DeleteAccountModal(props: Readonly<Props>): JSX.Element {
    const { cooldownDays, onClose } = props;
    const dispatch = useDispatch<ThunkDispatch>();
    const isMounted = useIsMounted();
    const username = useSelector((state: CombinedState) => state.auth.user?.username);
    const plugins = usePlugins((state: CombinedState) => state.plugins.components.accountDeletionDialog.items);
    const [confirmation, setConfirmation] = useState('');
    const [deleting, setDeleting] = useState(false);
    const [blockers, setBlockers] = useState<SerializedUserDeletionBlockers | null>(null);
    const deletionDate = formatDeletionDate(dayjs().add(cooldownDays, 'day'));

    const onDelete = useCallback(async (): Promise<void> => {
        setDeleting(true);
        const receivedBlockers = await dispatch(scheduleAccountDeletionAsync());
        if (isMounted()) {
            setBlockers(receivedBlockers);
            setDeleting(false);
        }
    }, []);

    if (blockers) {
        return (
            <Modal
                className='cvat-delete-account-blocked-modal'
                title={'Your account can\'t be deleted yet'}
                open
                width={620}
                onCancel={onClose}
                footer={<Button className='cvat-delete-account-blocked-close-button' onClick={onClose}>Close</Button>}
            >
                <DeleteAccountBlockers blockers={blockers} />
            </Modal>
        );
    }

    return (
        <Modal
            className='cvat-delete-account-modal'
            title='Delete your account?'
            open
            width={620}
            closable={!deleting}
            maskClosable={!deleting}
            keyboard={!deleting}
            onCancel={onClose}
            onOk={onDelete}
            okText='Delete account'
            okButtonProps={{
                className: 'cvat-delete-account-submit-button',
                danger: true,
                loading: deleting,
                disabled: confirmation !== username,
            }}
            cancelButtonProps={{ disabled: deleting }}
        >
            <Timeline
                className='cvat-delete-account-timeline'
                items={[{
                    key: 'deactivation',
                    children: (
                        <>
                            <Text strong>Right away</Text>
                            <div>Your account is deactivated. You, your API tokens and your scripts lose access.</div>
                        </>
                    ),
                }, {
                    key: 'cooldown',
                    children: (
                        <>
                            <Text strong>{`Until ${deletionDate}`}</Text>
                            <div>Changed your mind? Sign in and select &quot;Cancel deletion&quot;.</div>
                        </>
                    ),
                }, {
                    key: 'deletion',
                    children: (
                        <>
                            <Text strong>{`After ${deletionDate}`}</Text>
                            <ul>
                                <li>Your account and personal data are deleted.</li>
                                <li>
                                    Projects, tasks and cloud storages in your personal workspace,
                                    and organizations where you are the only member, are deleted with their data.
                                    This cannot be undone.
                                </li>
                                <li>What you created in organizations shared with other people stays there.</li>
                            </ul>
                        </>
                    ),
                }]}
            />
            {[...plugins].sort((a, b) => a.weight - b.weight).map(({ component: Component }, index) => (
                <Component key={index} />
            ))}
            <Form layout='vertical'>
                <Form.Item
                    label={(
                        <Text>
                            To confirm, enter your username:
                            {' '}
                            <Text strong>{username}</Text>
                        </Text>
                    )}
                >
                    <Input
                        className='cvat-delete-account-confirmation'
                        placeholder={username}
                        value={confirmation}
                        disabled={deleting}
                        onChange={(event: React.ChangeEvent<HTMLInputElement>) => {
                            setConfirmation(event.target.value);
                        }}
                    />
                </Form.Item>
            </Form>
        </Modal>
    );
}

export default React.memo(DeleteAccountModal);
