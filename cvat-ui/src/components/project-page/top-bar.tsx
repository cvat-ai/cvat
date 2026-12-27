// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import { MoreOutlined } from '@ant-design/icons';
import Button from 'antd/lib/button';
import Text from 'antd/lib/typography/Text';

import { Project } from 'cvat-core-wrapper';
import EditableResourceName from 'components/common/editable-resource-name';
import ActionsMenu from 'components/projects-page/actions-menu';

interface Props {
    projectInstance: Project;
    onUpdateProject: (project: Project) => Promise<Project>;
    extras: React.ReactNode;
}

export default function ProjectTopBar(props: Readonly<Props>): JSX.Element {
    const { projectInstance, onUpdateProject, extras } = props;

    return (
        <div className='cvat-resource-details-heading'>
            <div className='cvat-resource-details-heading-row'>
                <div className='cvat-resource-details-breadcrumb'>
                    <EditableResourceName resource={projectInstance} onUpdate={onUpdateProject} />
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
