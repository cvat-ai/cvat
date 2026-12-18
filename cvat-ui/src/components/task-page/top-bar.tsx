// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import { Row, Col } from 'antd/lib/grid';
import { MoreOutlined } from '@ant-design/icons';
import Button from 'antd/lib/button';
import Text from 'antd/lib/typography/Text';
import TaskActionsComponent from 'components/tasks-page/actions-menu';

import { Task } from 'cvat-core-wrapper';

interface DetailsComponentProps {
    taskInstance: Task;
    onUpdateTask: (task: Task) => Promise<Task>;
}

export default function DetailsComponent(props: DetailsComponentProps): JSX.Element {
    const { taskInstance, onUpdateTask } = props;

    return (
        <Row className='cvat-task-top-bar' justify='end' align='middle'>
            <Col>
                <TaskActionsComponent
                    taskInstance={taskInstance}
                    onUpdateTask={onUpdateTask}
                    triggerElement={(
                        <Button size='middle' className='cvat-task-page-actions-button cvat-actions-menu-button'>
                            <Text className='cvat-text-color'>Actions</Text>
                            <MoreOutlined className='cvat-menu-icon' />
                        </Button>
                    )}
                />
            </Col>
        </Row>
    );
}
