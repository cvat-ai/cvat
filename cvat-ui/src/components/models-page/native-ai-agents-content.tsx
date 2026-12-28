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

import './native-ai-agents-content.scss';

const docsUrl = 'https://docs.cvat.ai/docs';
const aiModelsGuide = `${docsUrl}/annotation/auto-annotation/ai-models/`;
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
            message='Native AI Agents are available in CVAT Online and CVAT Enterprise.'
        />
    );
}

function NativeAIAgentsContent(): JSX.Element {
    const overrides = useSelector((state: CombinedState) => (
        state.plugins.overridableComponents.modelsPage.addAIIntegrationModal.nativeAIAgentsNotice
    ));
    const Notice = overrides[overrides.length - 1] ?? AvailabilityNotice;

    return (
        <div className='cvat-native-ai-agents'>
            <Notice />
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
                    The agent polls CVAT for requests, runs the model on your hardware, and returns predictions to CVAT.
                </figcaption>
            </figure>

            <h3>Run an existing agent</h3>
            <p>
                Start with a ready-to-use wrapper such as YOLO or SAM2.
                Register the model with <code>cvat-cli function create-native</code> and start the agent with
                {' '}
                <code>cvat-cli function run-agent</code>.
                {' '}
                <a href={`${aiModelsGuide}#ready-to-use-models`} target='_blank' rel='noopener noreferrer'>
                    Browse agent examples
                </a>
            </p>

            <h3>Create an agent for your model</h3>
            <p>
                Write a Python function that loads your model and returns predictions in CVAT format.
                Choose the detection, interaction, or tracking interface for your use case.
                {' '}
                <a
                    href={`${docsUrl}/api_sdk/sdk/auto-annotation/#auto-annotation-interface`}
                    target='_blank'
                    rel='noopener noreferrer'
                >
                    Read the CVAT SDK guide
                </a>
            </p>

            <h3>Deploy your agent</h3>
            <ul className='cvat-native-ai-agents-deployment'>
                {deploymentOptions.map(({ label, url, description }) => (
                    <li key={url}>
                        <a href={url} target='_blank' rel='noopener noreferrer'>{label}</a>
                        <div>{description}</div>
                    </li>
                ))}
            </ul>
        </div>
    );
}

export default React.memo(NativeAIAgentsContent);
