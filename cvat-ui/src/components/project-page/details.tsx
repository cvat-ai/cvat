// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import dayjs from 'dayjs';
import { Row, Col } from 'antd/lib/grid';
import Text from 'antd/lib/typography/Text';

import { getCore, Project } from 'cvat-core-wrapper';
import LabelsEditor from 'components/labels-editor/labels-editor';
import BugTrackerEditor from 'components/task-page/bug-tracker-editor';
import UserSelector from 'components/task-page/user-selector';
import MdGuideControl from 'components/md-guide/md-guide-control';
import { CombinedState } from 'reducers';
import { usePlugins } from 'utils/hooks';
import ProjectTopBar from './top-bar';

const core = getCore();

interface DetailsComponentProps {
    project: Project;
    onUpdateProject: (project: Project, fields?: Parameters<Project['save']>[0]) => Promise<Project>;
}

export default function DetailsComponent(props: DetailsComponentProps): JSX.Element {
    const { project, onUpdateProject } = props;
    const extras = usePlugins(
        (state: CombinedState) => state.plugins.components.projectPage.details.topBar.extras,
        props,
    );

    return (
        <div data-cvat-project-id={project.id} className='cvat-project-details'>
            <ProjectTopBar
                projectInstance={project}
                onUpdateProject={onUpdateProject}
                extras={extras.sort((left, right) => left.weight - right.weight).map(({
                    component: Component,
                }, index) => (
                    <Component key={index} targetProps={props} />
                ))}
            />
            <Row justify='space-between' className='cvat-project-description'>
                <Col>
                    <Text type='secondary'>
                        Created
                        {project.owner ? ` by ${project.owner.username}` : null}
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
