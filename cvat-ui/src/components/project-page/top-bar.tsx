// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import { MoreOutlined } from '@ant-design/icons';
import Button from 'antd/lib/button';
import Text from 'antd/lib/typography/Text';

import { Project } from 'cvat-core-wrapper';
import ResourceDetailsHeading from 'components/common/resource-details-heading';
import ActionsMenu from 'components/projects-page/actions-menu';

interface DetailsComponentProps {
    projectInstance: Project;
    onUpdateProject: (project: Project) => Promise<Project>;
    extras: React.ReactNode;
}

export default function ProjectTopBar(props: DetailsComponentProps): JSX.Element {
    const { projectInstance, onUpdateProject, extras } = props;

    return (
        <ResourceDetailsHeading
            resource={projectInstance}
            onSave={() => onUpdateProject(projectInstance)}
            extras={extras}
            actions={(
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
            )}
        />
    );
}
