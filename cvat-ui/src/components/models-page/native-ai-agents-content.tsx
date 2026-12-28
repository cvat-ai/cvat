// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import {
    ArrowLeftOutlined, ArrowRightOutlined, HddOutlined, RobotOutlined,
} from '@ant-design/icons';
import Alert from 'antd/lib/alert';
import { useSelector } from 'react-redux';

import { CombinedState } from 'reducers';
import IntegrationGuideLinks from './integration-guide-links';

import './native-ai-agents-content.scss';

const docsUrl = 'https://docs.cvat.ai/docs';
const aiModelsGuide = `${docsUrl}/annotation/auto-annotation/ai-models/`;
const modelOptions = [
    {
        label: 'Use an existing model',
        url: `${aiModelsGuide}#ready-to-use-models`,
        description: 'Run a ready-to-use wrapper such as YOLO or SAM2.',
    },
    {
        label: 'Bring your own model',
        url: `${docsUrl}/api_sdk/sdk/auto-annotation/#auto-annotation-interface`,
        description: 'Write a Python wrapper with the CVAT SDK.',
    },
];
const deploymentOptions = [
    { label: 'Local with CVAT CLI', url: `${aiModelsGuide}#set-up-cvat-cli`, description: 'Run directly on your machine.' },
    {
        label: 'Docker Compose',
        url: `${docsUrl}/guides/compose-agents-userguide/`,
        description: 'Run the agent in a container.',
    },
    {
        label: 'Kubernetes with Helm',
        url: `${docsUrl}/guides/helm-agents-userguide/`,
        description: 'Deploy the agent to your cluster.',
    },
];

function AvailabilityNotice(): JSX.Element {
    return (
        <Alert
            type='warning'
            showIcon
            message={(
                <>
                    Native AI Agents are available in
                    {' '}
                    <a href='https://www.cvat.ai/cvat-online' target='_blank' rel='noopener noreferrer'>
                        CVAT Online
                    </a>
                    {' '}or{' '}
                    <a href='https://www.cvat.ai/enterprise' target='_blank' rel='noopener noreferrer'>
                        CVAT Enterprise
                    </a>
                    .
                </>
            )}
        />
    );
}

function NativeAIAgentsContent(): JSX.Element {
    const overrides = useSelector((state: CombinedState) => (
        state.plugins.overridableComponents.modelsPage.addAIIntegrationModal.nativeAIAgentsNotice
    ));
    const Notice = overrides[overrides.length - 1] ?? AvailabilityNotice;

    return (
        <div className='cvat-ai-integration-tab cvat-native-ai-agents'>
            <Notice />
            <section>
                <h3>How it works</h3>
                <figure className='cvat-native-ai-agents-flow'>
                    <div className='cvat-native-ai-agents-diagram' aria-hidden>
                        <div className='cvat-native-ai-agents-endpoint'>
                            <HddOutlined />
                            <strong>CVAT server</strong>
                        </div>
                        <div className='cvat-native-ai-agents-exchange'>
                            <div>
                                Annotation requests
                                <span className='cvat-native-ai-agents-arrow'>
                                    <ArrowRightOutlined />
                                </span>
                            </div>
                            <div>
                                Model predictions
                                <span className='cvat-native-ai-agents-arrow cvat-native-ai-agents-arrow-return'>
                                    <ArrowLeftOutlined />
                                </span>
                            </div>
                        </div>
                        <div className='cvat-native-ai-agents-endpoint'>
                            <RobotOutlined />
                            <strong>AI agent</strong>
                        </div>
                    </div>
                    <figcaption>
                        The agent runs the model on your hardware and sends predictions back to CVAT.
                    </figcaption>
                </figure>
            </section>
            <section>
                <h3>Choose a model</h3>
                <IntegrationGuideLinks links={modelOptions} />
            </section>
            <section>
                <h3>Deploy your agent</h3>
                <p>Register the model in CVAT, then choose where to run the agent.</p>
                <IntegrationGuideLinks links={deploymentOptions} />
            </section>
        </div>
    );
}

export default React.memo(NativeAIAgentsContent);
