// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useState } from 'react';
import dayjs from 'dayjs';
import { Row, Col } from 'antd/lib/grid';
import Title from 'antd/lib/typography/Title';
import Text from 'antd/lib/typography/Text';

import { getCore, Project } from 'cvat-core-wrapper';
import LabelsEditor from 'components/labels-editor/labels-editor';
import BugTrackerEditor from 'components/task-page/bug-tracker-editor';
import UserSelector from 'components/task-page/user-selector';
import MdGuideControl from 'components/md-guide/md-guide-control';
import { CombinedState } from 'reducers';
import { usePlugins } from 'utils/hooks';
import { formatUsername } from 'utils/username';

const core = getCore();

interface DetailsComponentProps {
    project: Project;
    onUpdateProject: (project: Project, fields?: Parameters<Project['save']>[0]) => Promise<Project>;
}

export default function DetailsComponent(props: DetailsComponentProps): JSX.Element {
    const { project, onUpdateProject } = props;
    const [projectName, setProjectName] = useState(project.name);
    const extras = usePlugins(
        (state: CombinedState) => state.plugins.components.projectPage.details.topBar.extras,
        props,
    );

    return (
        <div data-cvat-project-id={project.id} className='cvat-project-details'>
            <Row justify='space-between' align='middle'>
                <Col>
                    <Title
                        level={4}
                        editable={{
                            onChange: (value: string): void => {
                                setProjectName(value);
                                project.name = value;
                                onUpdateProject(project);
                            },
                        }}
                        className='cvat-text-color cvat-project-name'
                    >
                        {projectName}
                    </Title>
                </Col>
                <Col>
                    {extras.sort((left, right) => left.weight - right.weight).map(({
                        component: Component,
                    }, index) => (
                        <Component key={index} targetProps={props} />
                    ))}
                </Col>
            </Row>
            <Row justify='space-between' className='cvat-project-description'>
                <Col>
                    <Text type='secondary'>
                        {`Project #${project.id} created`}
                        {project.owner ? ` by ${formatUsername(project.owner)}` : null}
                        {` on ${dayjs(project.createdDate).format('MMMM Do YYYY')}`}
                    </Text>
                    <MdGuideControl instanceType='project' id={project.id} />
                    <BugTrackerEditor
                        instance={project}
                        onChange={(bugTracker): void => {
                            project.bugTracker = bugTracker;
                            onUpdateProject(project);
                        }}
                    />
                </Col>
                <Col>
                    <Text type='secondary'>Assigned to</Text>
                    <UserSelector
                        value={project.assignee}
                        onSelect={(user) => {
                            project.assignee = user;
                            onUpdateProject(project);
                        }}
                    />
                </Col>
            </Row>
            <LabelsEditor
                labels={project.labels.map((label) => label.toJSON())}
                onSubmit={(labels: any[]): Promise<Project> => (
                    onUpdateProject(project, {
                        labels: labels.map((labelData): any => new core.classes.Label(labelData)),
                    })
                )}
            />
        </div>
    );
}
