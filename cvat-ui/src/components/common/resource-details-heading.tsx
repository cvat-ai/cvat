// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useRef, useState } from 'react';
import { EditOutlined } from '@ant-design/icons';
import Button from 'antd/lib/button';
import Text, { TextProps } from 'antd/lib/typography/Text';

import { Project, Task } from 'cvat-core-wrapper';
import ResourceBreadcrumb from './resource-breadcrumb';

export function useResourceNameEdit(props: {
    resource: Project | Task;
    onSave: () => Promise<Project | Task>;
    onClose?: () => void;
}): {
    editable: NonNullable<Exclude<TextProps['editable'], boolean>>;
    emptyName: boolean;
    isSaving: boolean;
    clearValidation: () => void;
} {
    const { resource, onSave, onClose } = props;
    const [originalName, setOriginalName] = useState<string | null>(null);
    const [emptyName, setEmptyName] = useState(false);
    const [isSaving, setIsSaving] = useState(false);
    const saving = useRef(false);

    const closeEditor = (): void => {
        setOriginalName(null);
        setEmptyName(false);
        onClose?.();
    };

    const saveName = async (value: string): Promise<void> => {
        if (saving.current) return;

        const newName = value.trim();
        if (!newName) {
            setEmptyName(true);
            return;
        }

        const previousName = resource.name;
        if (newName === previousName) {
            closeEditor();
            return;
        }

        setEmptyName(false);
        saving.current = true;
        setIsSaving(true);
        try {
            resource.name = newName;
            await onSave();
            closeEditor();
        } catch {
            resource.name = previousName;
        } finally {
            saving.current = false;
            setIsSaving(false);
        }
    };

    return {
        editable: {
            editing: originalName !== null,
            text: originalName ?? undefined,
            onStart: () => setOriginalName(resource.name),
            onChange: saveName,
            onCancel: () => { if (!saving.current) closeEditor(); },
        },
        emptyName,
        isSaving,
        clearValidation: () => setEmptyName(false),
    };
}

export default function ResourceDetailsHeading(props: {
    resource: Project | Task;
    actions: JSX.Element;
    extras?: React.ReactNode;
    onSave: () => Promise<Project | Task>;
}): JSX.Element {
    const {
        resource, actions, extras, onSave,
    } = props;
    const renameButton = useRef<HTMLButtonElement>(null);
    const editor = useRef<HTMLDivElement>(null);
    const resourceType = resource instanceof Project ? 'Project' : 'Task';
    const renameLabel = `Rename ${resourceType.toLowerCase()}`;
    const {
        editable, emptyName, isSaving, clearValidation,
    } = useResourceNameEdit({
        resource,
        onSave,
        onClose: () => {
            if (editor.current?.contains(document.activeElement)) {
                requestAnimationFrame(() => renameButton.current?.focus());
            }
        },
    });

    return (
        <div className='cvat-resource-details-heading'>
            <div className='cvat-resource-details-heading-row'>
                <div className='cvat-resource-details-breadcrumb'>
                    <ResourceBreadcrumb resource={resource} />
                    <h1 className='cvat-resource-page-title'>{editable.text ?? resource.name}</h1>
                    <Button
                        ref={renameButton}
                        type='link'
                        aria-label={renameLabel}
                        aria-expanded={editable.editing}
                        icon={<EditOutlined />}
                        onClick={editable.onStart}
                    />
                </div>
                {extras}
                {actions}
            </div>
            {editable.editing && (
                <div
                    ref={editor}
                    className='cvat-resource-details-name-editor'
                    aria-busy={isSaving}
                    onInput={clearValidation}
                >
                    <Text
                        editable={{
                            ...editable,
                            tooltip: renameLabel,
                        }}
                    >
                        {editable.text}
                    </Text>
                    {emptyName && <Text type='danger' role='alert'>Enter a name.</Text>}
                </div>
            )}
        </div>
    );
}
