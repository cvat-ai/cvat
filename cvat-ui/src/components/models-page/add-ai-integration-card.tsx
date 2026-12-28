// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useState } from 'react';
import { PlusOutlined } from '@ant-design/icons';
import Card from 'antd/lib/card';
import Modal from 'antd/lib/modal';
import Tabs from 'antd/lib/tabs';

import config from 'config';
import IntegrationGuideLinks from './integration-guide-links';
import NativeAIAgentsContent from './native-ai-agents-content';

const title = 'New AI Integration';
const nuclioGuides = [
    {
        label: 'Enable Nuclio support',
        url: config.NUCLIO_GUIDE,
        description: 'Set up CVAT’s serverless component and configure GPU support if needed.',
    },
    {
        label: 'Add a custom Nuclio function',
        url: config.NUCLIO_CUSTOM_MODEL_GUIDE,
        description: 'Package your model as a serverless function and deploy it to Nuclio.',
    },
];

function NuclioIntegrationContent(): JSX.Element {
    return (
        <div className='cvat-ai-integration-tab cvat-nuclio-integration'>
            <section>
                <h3>Before you start</h3>
                <p>Deploy a model as a Nuclio function on your self-hosted CVAT instance.</p>
                <dl>
                    <div>
                        <dt>Access required</dt>
                        <dd>You need access to the infrastructure running CVAT and Nuclio.</dd>
                    </div>
                    <div>
                        <dt>Who can use it</dt>
                        <dd>All users and organizations on the instance can use the deployed model.</dd>
                    </div>
                </dl>
            </section>
            <section>
                <h3>Setup guides</h3>
                <IntegrationGuideLinks links={nuclioGuides} />
            </section>
        </div>
    );
}

export default function AddAIIntegrationCard(): JSX.Element {
    const [open, setOpen] = useState(false);
    const openModal = (): void => setOpen(true);
    const closeModal = (): void => setOpen(false);

    return (
        <>
            <Card
                hoverable
                className='cvat-add-ai-integration-card'
                role='button'
                tabIndex={0}
                aria-haspopup='dialog'
                onClick={openModal}
                onKeyDown={(event) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        openModal();
                    }
                }}
            >
                <span className='cvat-add-ai-integration-icon-panel' aria-hidden>
                    <PlusOutlined className='cvat-add-ai-integration-icon' />
                </span>
                <span className='cvat-add-ai-integration-text-panel'>
                    <span className='cvat-add-ai-integration-title'>{title}</span>
                    <span className='cvat-add-ai-integration-description'>Connect an AI annotations assistant</span>
                </span>
            </Card>
            <Modal
                className='cvat-add-ai-integration-modal'
                title={title}
                open={open}
                onCancel={closeModal}
                width={640}
                destroyOnClose
                footer={null}
            >
                <div className='cvat-ai-integration-overview'>
                    <p>
                        Connect a model to annotate frames or entire tasks, depending on its capabilities.
                    </p>
                    <ul>
                        <li>
                            <strong>Auto-labeling</strong>
                            <span>Generate boxes, masks, tags, or poses.</span>
                        </li>
                        <li>
                            <strong>Prompting</strong>
                            <span>Segment objects from clicks or boxes.</span>
                        </li>
                        <li>
                            <strong>Tracking</strong>
                            <span>Follow objects across frames.</span>
                        </li>
                    </ul>
                </div>
                <Tabs
                    items={[
                        {
                            key: 'native-ai-agents',
                            label: 'Native AI Agents',
                            children: <NativeAIAgentsContent />,
                        },
                        {
                            key: 'nuclio',
                            label: 'Nuclio',
                            children: <NuclioIntegrationContent />,
                        },
                    ]}
                />
            </Modal>
        </>
    );
}
