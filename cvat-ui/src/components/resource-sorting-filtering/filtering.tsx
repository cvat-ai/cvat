// Copyright (C) 2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useState, useEffect, useRef } from 'react';
import {
    Builder, BuilderProps, Config, AntdConfig, ImmutableTree, Query, Utils as QbUtils,
} from '@react-awesome-query-builder/antd';
import '@modules/@react-awesome-query-builder/antd/css/styles.css';
import {
    DownOutlined, FilterFilled, FilterOutlined,
} from '@ant-design/icons';
import Popover from 'antd/lib/popover';
import Space from 'antd/lib/space';
import Button from 'antd/lib/button';
import Checkbox, { CheckboxChangeEvent } from 'antd/lib/checkbox/Checkbox';
import Menu from 'antd/lib/menu';
import { useSelector } from 'react-redux';
import jsonLogic from 'json-logic-js';
import { CombinedState } from 'reducers';
import { User } from 'cvat-core-wrapper';
import { useScopedState } from 'utils/scoped-state';
import useOutsideClick from './use-outside-click';

interface ResourceFilterProps {
    stateKey?: string;
    predefinedVisible?: boolean;
    recentVisible: boolean;
    builderVisible: boolean;
    value: string | null;
    resetValue?: string | null;
    disabled?: boolean;
    compact?: boolean;
    onPredefinedVisibleChange?: (visible: boolean) => void;
    onBuilderVisibleChange(visible: boolean): void;
    onRecentVisibleChange(visible: boolean): void;
    onApplyFilter(filter: string | null): void;
}

interface AppliedFilter {
    predefined: string[] | null;
    recent: string | null;
    built: string | null;
}

const defaultAppliedFilter: AppliedFilter = {
    predefined: null,
    recent: null,
    built: null,
};

function readStoredFilters(storageKey: string): string[] {
    try {
        const filters: unknown = JSON.parse(localStorage.getItem(storageKey) || '[]');
        return Array.isArray(filters) ? filters.filter((filter): filter is string => typeof filter === 'string') : [];
    } catch {
        return [];
    }
}

function keepFilterInLocalStorage(filter: string, storageKey: string, capacity: number): void {
    const savedItems = Array.from(new Set([filter, ...readStoredFilters(storageKey)])).slice(0, capacity);
    try {
        localStorage.setItem(storageKey, JSON.stringify(savedItems));
    } catch (error) {
        console.warn('Could not save recent filters', error);
    }
}

function receiveRecentFilters(
    storageKeys: string[], config: Config, capacity: number,
): { value: string; label: string }[] {
    if (!capacity) return [];

    const recent = new Map<string, string>();
    for (const saved of storageKeys.flatMap(readStoredFilters)) {
        try {
            const logic = JSON.parse(saved, (key, value) => {
                if (key === 'var' && value === 'updatedDate' && config.fields.updated_date) return 'updated_date';
                if (key === 'var' && value === 'updated_date' && config.fields.updatedDate) return 'updatedDate';
                return value;
            });
            if (jsonLogic.uses_data(logic).some((field) => !QbUtils.ConfigUtils.getFieldConfig(config, field))) {
                continue;
            }

            const tree = QbUtils.loadFromJsonLogic(logic, config);
            if (!tree || !QbUtils.isValidTree(tree, config)) continue;
            const label = QbUtils.queryString(tree, config);
            if (label) recent.set(JSON.stringify(logic), label);
            if (recent.size === capacity) break;
        } catch {
            // A malformed saved rule must not hide other recent filters.
            continue;
        }
    }
    return Array.from(recent, ([value, label]) => ({ value, label }));
}

function isValidTree(tree: ImmutableTree, config: Config): boolean {
    return (QbUtils.queryString(tree, config) || '').trim().length > 0 && QbUtils.isValidTree(tree, config);
}

function unite(filters: string[]): string {
    if (filters.length > 1) {
        return JSON.stringify({
            and: filters.map((filter: string): JSON => JSON.parse(filter)),
        });
    }

    return filters[0];
}

function splitFilterIntoPredefined(predefinedFilters: string[], filter: string): string[] | null {
    if (predefinedFilters.includes(filter)) {
        return [filter];
    }

    const parsedFilter = JSON.parse(filter);
    const filterKeys = Object.keys(parsedFilter);
    if (filterKeys.length === 1 && filterKeys[0] === 'and') {
        const subFilters = parsedFilter.and.map((value: object) => JSON.stringify(value)) as string[];
        if (subFilters.every((subFilter) => predefinedFilters.includes(subFilter))) {
            return subFilters;
        }
    }

    return null;
}

function getPredefinedFilters(
    user: User,
    predefinedFilterValues?: Record<string, string>,
): Record<string, string> | null {
    let result: Record<string, string> | null = null;
    if (user && predefinedFilterValues) {
        result = {};
        for (const key of Object.keys(predefinedFilterValues)) {
            result[key] = predefinedFilterValues[key].replace('<username>', `${user.username}`);
        }
    }

    return result;
}

function renderBuilder(builderProps: BuilderProps): JSX.Element {
    return (
        <div className='query-builder-container'>
            <div className='query-builder'>
                <Builder {...builderProps} />
            </div>
        </div>
    );
}

/**
 * Creates a reusable resource filter that lets users combine quick filters, recall recently applied filters,
 * or construct a custom filter with the query builder. Selecting one filtering mode replaces selections made in
 * the others, while multiple quick filters can be combined. The component keeps its controls synchronized with
 * the filter supplied by the parent and reports newly applied or cleared filters through the provided callback.
 * The first storage key receives new filters. Additional keys supply previously saved filters.
 */
export default function ResourceFilterHOC(
    filtrationCfg: Partial<Config>,
    localStorageRecentKeyword: string | string[],
    localStorageRecentCapacity: number,
    predefinedFilterValues?: Record<string, string>,
): React.FunctionComponent<ResourceFilterProps> {
    const config: Config = {
        ...AntdConfig,
        ...filtrationCfg,
        settings: { ...AntdConfig.settings, ...filtrationCfg.settings, showErrorMessage: true },
    };
    const storageKeys = typeof localStorageRecentKeyword === 'string' ?
        [localStorageRecentKeyword] : localStorageRecentKeyword;
    const defaultTree = QbUtils.checkTree(
        QbUtils.loadTree({ id: QbUtils.uuid(), type: 'group' }), config,
    ) as ImmutableTree;

    function ResourceFilterComponent(props: ResourceFilterProps): JSX.Element {
        const {
            predefinedVisible, builderVisible, recentVisible, value,
            onPredefinedVisibleChange, onBuilderVisibleChange, onRecentVisibleChange, onApplyFilter,
            disabled, stateKey, compact, resetValue = null,
        } = props;

        const user = useSelector((state: CombinedState) => state.auth.user);
        const [recentFilters, setRecentFilters] = useState<ReturnType<typeof receiveRecentFilters>>([]);
        const [appliedFilter, setAppliedFilter] = useScopedState(
            stateKey ? `${stateKey}:applied` : undefined, defaultAppliedFilter,
        );
        const [state, setState] = useScopedState<ImmutableTree>(stateKey ? `${stateKey}:tree` : undefined, defaultTree);
        const initialized = useRef(false);
        const [lastValue, setLastValue] = useScopedState(stateKey ? `${stateKey}:value` : undefined, value);

        const predefinedFilters = getPredefinedFilters(user, predefinedFilterValues);

        useEffect(() => {
            const restoreDraft = !initialized.current && stateKey && state !== defaultTree && lastValue === value;
            initialized.current = true;
            setLastValue(value);
            if (restoreDraft) return;

            try {
                if (value && value !== '{}') {
                    const tree = QbUtils.loadFromJsonLogic(JSON.parse(value), config);
                    if (tree && isValidTree(tree, config)) {
                        setAppliedFilter({
                            ...defaultAppliedFilter,
                            recent: appliedFilter.recent === value ? value : null,
                            predefined: splitFilterIntoPredefined(Object.values(predefinedFilters ?? {}), value),
                            built: value,
                        });
                        setState(tree);
                    }
                } else {
                    setState(defaultTree);
                    setAppliedFilter(defaultAppliedFilter);
                }
            } catch {
                // Ignore filters the builder cannot parse.
            }
        }, [value]);

        useOutsideClick(builderVisible || !!predefinedVisible, () => {
            if (builderVisible) onBuilderVisibleChange(false);
            if (predefinedVisible) onPredefinedVisibleChange?.(false);
        });

        function applyFilter(selection: Partial<AppliedFilter>): void {
            const next = { ...defaultAppliedFilter, ...selection };
            const filter = next.predefined?.length ? unite(next.predefined) : next.recent ?? next.built;
            setAppliedFilter(next);
            if (filter !== value) {
                onApplyFilter(filter);
            } else if (next.recent) {
                // Selecting the same recent filter discards any unapplied edits in the builder.
                setState(QbUtils.loadFromJsonLogic(JSON.parse(next.recent), config));
            }
        }

        const filterIcon = appliedFilter.built || appliedFilter.recent ? <FilterFilled /> : <FilterOutlined />;

        return (
            <div className='cvat-resource-page-filters'>
                {
                    predefinedFilters && onPredefinedVisibleChange ? (
                        <Popover
                            destroyTooltipOnHide
                            open={predefinedVisible}
                            overlayInnerStyle={{ padding: 0 }}
                            placement='bottomLeft'
                            content={(
                                <div className='cvat-resource-page-predefined-filters-list'>
                                    {Object.keys(predefinedFilters).map((key: string): JSX.Element => (
                                        <Checkbox
                                            checked={appliedFilter.predefined?.includes(predefinedFilters[key])}
                                            onChange={(event: CheckboxChangeEvent) => {
                                                const selected = appliedFilter.predefined ?? [];
                                                const next = event.target.checked ?
                                                    [...selected, predefinedFilters[key]] :
                                                    selected.filter((filter) => filter !== predefinedFilters[key]);
                                                applyFilter({
                                                    predefined: next.length ? next : null,
                                                });
                                            }}
                                            key={key}
                                        >
                                            {key}
                                        </Checkbox>
                                    )) }
                                </div>
                            )}
                        >
                            <Button
                                className='cvat-quick-filters-button'
                                type='default'
                                onClick={() => onPredefinedVisibleChange(!predefinedVisible)}
                            >
                                Quick filters
                                { appliedFilter.predefined ?
                                    <FilterFilled /> :
                                    <FilterOutlined />}
                            </Button>
                        </Popover>
                    ) : null
                }
                <Popover
                    placement='bottomRight'
                    open={builderVisible}
                    destroyTooltipOnHide
                    overlayInnerStyle={{ padding: 0 }}
                    content={(
                        <div className='cvat-resource-page-filters-builder'>
                            { recentFilters.length ? (
                                <Popover
                                    placement='bottomRight'
                                    open={recentVisible}
                                    destroyTooltipOnHide
                                    overlayInnerStyle={{ padding: 0 }}
                                    content={(
                                        <div className='cvat-resource-page-recent-filters-list'>
                                            <Menu selectable={false}>
                                                {recentFilters.map(({ value: recent, label }): JSX.Element => (
                                                    <Menu.Item
                                                        key={recent}
                                                        onClick={() => {
                                                            if (appliedFilter.recent === recent) {
                                                                applyFilter({});
                                                            } else {
                                                                applyFilter({ recent });
                                                            }
                                                        }}
                                                    >
                                                        {label}
                                                    </Menu.Item>
                                                ))}
                                            </Menu>
                                        </div>
                                    )}
                                >
                                    <Button
                                        className='cvat-recent-filters-button'
                                        size='small'
                                        type='text'
                                        onClick={
                                            () => onRecentVisibleChange(!recentVisible)
                                        }
                                    >
                                        Recent
                                        <DownOutlined />
                                    </Button>
                                </Popover>
                            ) : null}

                            <Query
                                {...config}
                                onChange={setState}
                                value={state}
                                renderBuilder={renderBuilder}
                            />
                            <Space className='cvat-resource-page-filters-space'>
                                <Button
                                    className='cvat-reset-filters-button'
                                    disabled={!resetValue && !QbUtils.queryString(state, config)}
                                    size='small'
                                    onClick={() => {
                                        const tree = resetValue ?
                                            QbUtils.loadFromJsonLogic(JSON.parse(resetValue), config) : defaultTree;
                                        if (!tree) throw new Error('Invalid reset filter');
                                        setState(tree);
                                        applyFilter({
                                            predefined: resetValue ? null : appliedFilter.predefined,
                                            built: resetValue,
                                        });
                                    }}
                                >
                                    Reset
                                </Button>
                                <Button
                                    className='cvat-apply-filters-button'
                                    disabled={!QbUtils.isValidTree(state, config)}
                                    size='small'
                                    type='primary'
                                    onClick={() => {
                                        const filter = QbUtils.jsonLogicFormat(state, config).logic;
                                        const stringified = filter ? JSON.stringify(filter) : null;
                                        if (stringified && localStorageRecentCapacity) {
                                            keepFilterInLocalStorage(
                                                stringified, storageKeys[0], localStorageRecentCapacity,
                                            );
                                        }
                                        onBuilderVisibleChange(false);
                                        applyFilter({ built: stringified });
                                    }}
                                >
                                    Apply
                                </Button>
                            </Space>
                        </div>
                    )}
                >
                    <Button
                        disabled={disabled}
                        className='cvat-switch-filters-constructor-button'
                        type={compact ? 'text' : 'default'}
                        icon={filterIcon}
                        iconPosition='end'
                        aria-label={compact ? 'Filter jobs' : undefined}
                        title={compact ? 'Filter jobs' : undefined}
                        aria-expanded={builderVisible}
                        onClick={() => {
                            if (!builderVisible) {
                                setRecentFilters(receiveRecentFilters(storageKeys, config, localStorageRecentCapacity));
                            }
                            onBuilderVisibleChange(!builderVisible);
                        }}
                    >
                        {!compact && 'Filter'}
                    </Button>
                </Popover>
                {!compact && (
                    <Button
                        className='cvat-clear-filters-button'
                        disabled={
                            disabled || !(appliedFilter.built || appliedFilter.predefined || appliedFilter.recent)
                        }
                        size='small'
                        type='link'
                        onClick={() => applyFilter({})}
                    >
                        Clear filters
                    </Button>
                )}
            </div>
        );
    }

    return React.memo(ResourceFilterComponent);
}
