// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useState } from 'react';
import { PlusOutlined } from '@ant-design/icons';
import Card from 'antd/lib/card';
import Modal from 'antd/lib/modal';
import Tabs, { TabsProps } from 'antd/lib/tabs';
import { useSelector } from 'react-redux';

import config from 'config';
import { CombinedState } from 'reducers';
import { usePlugins } from 'utils/hooks';
import NativeAIAgentsContent from './native-ai-agents-content';

const title = 'New AI Integration';

export interface AIIntegrationTabProps {
    onClose: () => void;
}

type TabItem = NonNullable<TabsProps['items']>[number];

export type AIIntegrationTabComponent = React.ComponentType<AIIntegrationTabProps> & {
    tab: Pick<TabItem, 'key' | 'label'>;
};

function InstanceIntegrationContent(): JSX.Element {
    return (
        <>
            <p>
                Deploy your own model as a Nuclio function on a self-hosted CVAT instance.
                You need access to the infrastructure that runs CVAT and Nuclio.
            </p>
            <p>
                Deployed models are available to all users and organizations on the instance.
            </p>
            <ol>
                <li>
                    <a href={config.NUCLIO_GUIDE} target='_blank' rel='noopener noreferrer'>
                        Enable support for Nuclio functions
                    </a>
                    <p>Set up CVAT’s serverless component and configure GPU support if needed.</p>
                </li>
                <li>
                    <a href={config.NUCLIO_CUSTOM_MODEL_GUIDE} target='_blank' rel='noopener noreferrer'>
                        Add a custom Nuclio function
                    </a>
                    <p>Package your model as a serverless function and deploy it to Nuclio.</p>
                </li>
            </ol>
        </>
    );
}

export default function AddAIIntegrationCard(): JSX.Element {
    const [open, setOpen] = useState(false);
    const isVerified = useSelector((state: CombinedState) => !!state.auth.user?.isVerified);
    const pluginTabs = usePlugins(
        (state: CombinedState) => state.plugins.components.modelsPage.addAIIntegrationModal.tabs.items,
        { isVerified },
    );
    const openModal = (): void => setOpen(true);
    const closeModal = (): void => setOpen(false);
    const tabs = [
        {
            weight: 0,
            item: {
                key: 'native-ai-agents',
                label: 'Native AI Agents',
                children: <NativeAIAgentsContent />,
            },
        },
        {
            weight: 10,
            item: {
                key: 'nuclio',
                label: 'Nuclio',
                children: <InstanceIntegrationContent />,
            },
        },
        ...pluginTabs.map(({ component, weight }) => {
            const Tab: AIIntegrationTabComponent = component;
            return {
                weight,
                item: { ...Tab.tab, children: <Tab onClose={closeModal} /> },
            };
        }),
    ].sort((first, second) => first.weight - second.weight);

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
                title={title}
                open={open}
                onCancel={closeModal}
                width={640}
                destroyOnClose
                footer={null}
            >
                <div className='cvat-ai-integration-overview'>
                    <p>
                        Connect an AI model as an agent to CVAT to automate annotation.
                        Depending on the model, you can annotate individual frames or process a whole task.
                    </p>
                    <ul>
                        <li>
                            <strong>Auto-labeling</strong>
                            {' '}
                            detects objects, segments regions, or predicts tags and poses.
                        </li>
                        <li><strong>Prompting</strong> segments objects from clicks or bounding boxes.</li>
                        <li><strong>Tracking</strong> follows objects across video frames.</li>
                    </ul>
                </div>
                <h3 className='cvat-ai-integration-options-title'>Integration options</h3>
                <Tabs items={tabs.map(({ item }) => item)} />
            </Modal>
        </>
    );
}
