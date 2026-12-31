// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useState } from 'react';
import { useSelector } from 'react-redux';
import Button from 'antd/lib/button';
import Card from 'antd/lib/card';
import Text from 'antd/lib/typography/Text';

import { CombinedState } from 'reducers';
import DeleteAccountModal from './delete-account-modal';

function DeleteAccountCard(): JSX.Element {
    const cooldownDays = useSelector(
        (state: CombinedState) => state.serverConfiguration.data.account_deletion.cooldown_days,
    );
    const [modalVisible, setModalVisible] = useState(false);

    return (
        <Card title='Delete account' className='cvat-profile-delete-account-card'>
            <Text>
                {'Delete your account and your personal data. ' +
                    `You have ${cooldownDays} ${cooldownDays === 1 ? 'day' : 'days'} to change your mind.`}
            </Text>
            <Button
                danger
                type='primary'
                className='cvat-profile-delete-account-button'
                onClick={() => setModalVisible(true)}
            >
                Delete account
            </Button>
            {modalVisible && (
                <DeleteAccountModal cooldownDays={cooldownDays} onClose={() => setModalVisible(false)} />
            )}
        </Card>
    );
}

export default React.memo(DeleteAccountCard);
