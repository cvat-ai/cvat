// Copyright (C) 2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useEffect, useState } from 'react';
import { SortableContainer, SortableElement } from 'react-sortable-hoc';
import {
    OrderedListOutlined, SortAscendingOutlined, SortDescendingOutlined,
} from '@ant-design/icons';
import Button from 'antd/lib/button';
import Popover from 'antd/lib/popover';
import Radio from 'antd/lib/radio';

import CVATTooltip from 'components/common/cvat-tooltip';
import { usePrevious } from 'utils/hooks';
import { shallowEqual } from 'utils/redux';

interface SortingFieldsProps {
    sortingFields: string[];
    defaultFields: string[];
    onApplySorting(sorting: string | null): void;
}

type Props = SortingFieldsProps & ({
    inline: true;
    visible?: never;
    disabled?: never;
    onVisibleChange?: never;
} | {
    inline?: false;
    visible: boolean;
    disabled?: boolean;
    onVisibleChange(visible: boolean): void;
});

const ANCHOR_KEYWORD = '__anchor__';

function sortKey(label: string): string {
    return label.toLowerCase().replace(/\s/g, '_');
}

export function getSortLabel(field: string, sortingFields: string[]): string | undefined {
    const key = sortKey(field.replace(/^-/, ''));
    return sortingFields.find((label) => sortKey(label) === key);
}

function getInitialItems(defaultFields: string[], sortingFields: string[]): string[] {
    const active = new Map<string, string>();
    for (const field of defaultFields) {
        const label = getSortLabel(field, sortingFields);
        if (label) active.set(label, field.startsWith('-') ? `-${label}` : label);
    }

    return [...active.values(), ANCHOR_KEYWORD, ...sortingFields.filter((label) => !active.has(label))];
}

function getActiveSort(items: string[]): string {
    return items.slice(0, items.indexOf(ANCHOR_KEYWORD)).map(sortKey).join(',');
}

interface SortableItemProps {
    label: string;
    active: boolean;
    descending: boolean;
    onToggle(): void;
}

const SortableItem = SortableElement<SortableItemProps>(
    ({
        label, active, descending, onToggle,
    }: SortableItemProps): JSX.Element => {
        if (label === ANCHOR_KEYWORD) return <hr className='cvat-sorting-anchor' />;

        return (
            <div className='cvat-sorting-field'>
                <Radio.Button disabled={!active}>{label}</Radio.Button>
                <div>
                    <CVATTooltip title={descending ? 'Descending sort' : 'Ascending sort'}>
                        <Button
                            className='cvat-switch-sort-order-button'
                            type='text'
                            disabled={!active}
                            onClick={onToggle}
                        >
                            {descending ? <SortDescendingOutlined /> : <SortAscendingOutlined />}
                        </Button>
                    </CVATTooltip>
                </div>
            </div>
        );
    },
);

interface SortableListProps {
    items: string[];
    onToggle(index: number): void;
}

const SortableList = SortableContainer<SortableListProps>(
    ({ items, onToggle }: SortableListProps): JSX.Element => {
        const anchorIndex = items.indexOf(ANCHOR_KEYWORD);
        return (
            <div className='cvat-resource-page-sorting-list'>
                {items.map((field, index) => {
                    const label = field.replace(/^-/, '');
                    return (
                        <SortableItem
                            key={label}
                            index={index}
                            label={label}
                            active={index < anchorIndex}
                            descending={field.startsWith('-')}
                            onToggle={() => onToggle(index)}
                        />
                    );
                })}
            </div>
        );
    },
);

function SortingEditor(props: Readonly<SortingFieldsProps>): JSX.Element {
    const { sortingFields, defaultFields, onApplySorting } = props;
    const [items, setItems] = useState(() => getInitialItems(defaultFields, sortingFields));
    const previousFields = usePrevious(defaultFields);

    useEffect(() => {
        if (previousFields && !shallowEqual(previousFields, defaultFields)) {
            setItems(getInitialItems(defaultFields, sortingFields));
        }
    }, [defaultFields, previousFields, sortingFields]);

    function updateItems(nextItems: string[]): void {
        setItems(nextItems);
        const sort = getActiveSort(nextItems);
        if (sort !== getActiveSort(items)) onApplySorting(sort || null);
    }

    return (
        <SortableList
            items={items}
            onToggle={(index) => {
                const nextItems = [...items];
                const field = items[index];
                nextItems[index] = field.startsWith('-') ? field.slice(1) : `-${field}`;
                updateItems(nextItems);
            }}
            onSortEnd={({ oldIndex, newIndex }) => {
                if (oldIndex === newIndex) return;
                const nextItems = [...items];
                const [moved] = nextItems.splice(oldIndex, 1);
                nextItems.splice(newIndex, 0, moved);
                const anchorIndex = nextItems.indexOf(ANCHOR_KEYWORD);
                updateItems(nextItems.map((field, index) => (index > anchorIndex ? field.replace(/^-/, '') : field)));
            }}
            helperClass='cvat-sorting-dragged-item'
            shouldCancelStart={({ target }) => (
                target instanceof Element &&
                Boolean(target.closest('button, input, textarea, select, option, [contenteditable="true"]'))
            )}
        />
    );
}

function SortingComponent(props: Readonly<Props>): JSX.Element {
    const {
        visible, onVisibleChange, disabled, inline, ...editorProps
    } = props;
    const editor = <SortingEditor {...editorProps} />;
    if (inline) return editor;

    return (
        <Popover
            destroyTooltipOnHide
            trigger='click'
            open={visible}
            onOpenChange={onVisibleChange}
            placement='bottomLeft'
            overlayInnerStyle={{ padding: 0 }}
            content={editor}
        >
            <Button
                disabled={disabled}
                className='cvat-switch-sort-constructor-button'
                type='default'
            >
                Sort by
                <OrderedListOutlined />
            </Button>
        </Popover>
    );
}

export default React.memo(SortingComponent);
