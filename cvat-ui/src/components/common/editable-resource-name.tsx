// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useState } from 'react';
import Title from 'antd/lib/typography/Title';

import { Project, Task } from 'cvat-core-wrapper';
import ResourceBreadcrumb from './resource-breadcrumb';

interface Props<T extends Project | Task> {
    resource: T;
    onUpdate(resource: T): Promise<T>;
}

export default function EditableResourceName<T extends Project | Task>(props: Readonly<Props<T>>): JSX.Element {
    const { resource, onUpdate } = props;
    const [saving, setSaving] = useState(false);
    const className = resource instanceof Project ? 'cvat-project-name' : 'cvat-task-name';

    async function rename(name: string): Promise<void> {
        if (!name || name === resource.name || saving) return;

        const previousName = resource.name;
        setSaving(true);
        try {
            resource.name = name;
            await onUpdate(resource);
        } catch {
            // The update action reports the error. Restore the name in both the card and the breadcrumb.
            resource.name = previousName;
        } finally {
            setSaving(false);
        }
    }

    return (
        <>
            <ResourceBreadcrumb resource={resource} />
            <Title level={4} editable={{ onChange: rename }} className={`cvat-text-color ${className}`}>
                {resource.name}
            </Title>
        </>
    );
}
