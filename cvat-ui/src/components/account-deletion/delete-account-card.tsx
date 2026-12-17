// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

// PROTOTYPE: account deletion with a cooldown

import React, { useState } from 'react';
import { Col, Row } from 'antd/lib/grid';
import Card from 'antd/lib/card';
import Typography from 'antd/lib/typography';
import Button from 'antd/lib/button';

import DeleteAccountModal from './delete-account-modal';
import { useCooldownDays } from './api';

function DeleteAccountCard(): JSX.Element | null {
    const [modalOpen, setModalOpen] = useState(false);
    const cooldownDays = useCooldownDays();

    if (cooldownDays === null) {
        return null;
    }

    return (
        <Card
            title='Delete account'
            className='cvat-security-delete-account-card'
            style={{ marginBottom: 16 }}
        >
            <Row justify='space-between' align='middle' wrap={false} gutter={16}>
                <Col>
                    <Typography.Text>
                        {'Delete your account and your personal data. ' +
                            `You have ${cooldownDays} days to change your mind.`}
                    </Typography.Text>
                </Col>
                <Col>
                    <Button
                        type='primary'
                        danger
                        className='cvat-security-delete-account-button'
                        onClick={() => setModalOpen(true)}
                    >
                        Delete account
                    </Button>
                </Col>
            </Row>
            {modalOpen && <DeleteAccountModal onClose={() => setModalOpen(false)} />}
        </Card>
    );
}

export default React.memo(DeleteAccountCard);
