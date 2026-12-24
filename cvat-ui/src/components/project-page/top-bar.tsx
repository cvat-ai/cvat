// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useState } from 'react';
import { MoreOutlined } from '@ant-design/icons';
import Button from 'antd/lib/button';
import Text from 'antd/lib/typography/Text';
import Title from 'antd/lib/typography/Title';

import { Project } from 'cvat-core-wrapper';
import ResourceBreadcrumb from 'components/common/resource-breadcrumb';
import ActionsMenu from 'components/projects-page/actions-menu';

interface DetailsComponentProps {
    projectInstance: Project;
    onUpdateProject: (project: Project) => Promise<Project>;
    extras: React.ReactNode;
}

export default function ProjectTopBar(props: DetailsComponentProps): JSX.Element {
    const { projectInstance, onUpdateProject, extras } = props;
    const [projectName, setProjectName] = useState(projectInstance.name);

    return (
        <div className='cvat-resource-details-heading'>
            <div className='cvat-resource-details-heading-row'>
                <div className='cvat-resource-details-breadcrumb'>
                    <ResourceBreadcrumb resource={projectInstance} />
                    <Title
                        level={4}
                        editable={{
                            onChange: (value: string): void => {
                                if (!value || value === projectInstance.name) return;

                                const previousName = projectInstance.name;
                                projectInstance.name = value;
                                setProjectName(value);
                                onUpdateProject(projectInstance).catch(() => {
                                    projectInstance.name = previousName;
                                    setProjectName(previousName);
                                });
                            },
                        }}
                        className='cvat-text-color cvat-project-name'
                    >
                        {projectName}
                    </Title>
                </div>
                {extras}
                <div className='cvat-project-top-bar-actions'>
                    <ActionsMenu
                        projectInstance={projectInstance}
                        onUpdateProject={onUpdateProject}
                        triggerElement={(
                            <Button size='middle' className='cvat-project-page-actions-button'>
                                <Text className='cvat-text-color'>Actions</Text>
                                <MoreOutlined className='cvat-menu-icon' />
                            </Button>
                        )}
                    />
                </div>
            </div>
        </div>
    );
}
