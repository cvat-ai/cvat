// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useState } from 'react';
import Icon, { OrderedListOutlined } from '@ant-design/icons';
import Button from 'antd/lib/button';
import Popover from 'antd/lib/popover';
import Space from 'antd/lib/space';
import Text from 'antd/lib/typography/Text';

import type { Job } from 'cvat-core-wrapper';
import {
    FirstIcon, PreviousIcon, NextIcon, LastIcon,
} from 'icons';
import CVATTooltip from 'components/common/cvat-tooltip';
import { getSortLabel, ResourceFilterHOC, SortingComponent } from 'components/resource-sorting-filtering';
import {
    config, DEFAULT_JOB_SORT, jobSortingFields, localStorageRecentCapacity, localStorageRecentKeyword,
} from 'components/jobs-page/jobs-filter-configuration';
import type { JobDestination } from './job-queue';
import useJobNavigation, { JobLink, JobProgress } from './use-job-navigation';

import './job-navigation.scss';

const JobQueueFilter = ResourceFilterHOC(config, localStorageRecentKeyword, localStorageRecentCapacity);

type JobMenu = 'filter' | 'recent' | 'sort' | null;

function formatProgress(progress: JobProgress | undefined, failed: boolean): string {
    if (failed) return 'Could not load jobs';
    if (!progress) return 'Loading jobs…';

    const { position, total } = progress;
    if (position !== null) return total === 1 ? '1/1' : `${position} of ${total}`;
    if (!total) return 'No matches';
    return total === 1 ? '1 match' : `${total} matches`;
}

function renderJobPreview(target: JobDestination, actionLabel?: string): JSX.Element {
    const { projectName, taskName } = target;
    return (
        <>
            {actionLabel && <div>{actionLabel}</div>}
            <div className='cvat-job-navigation-tooltip-path'>
                {projectName && (
                    <>
                        <span className='cvat-job-navigation-tooltip-name'>{projectName}</span>
                        <span aria-hidden='true'>{' / '}</span>
                    </>
                )}
                <span className='cvat-job-navigation-tooltip-name'>{taskName ?? `Task #${target.taskId}`}</span>
                <span aria-hidden='true'>{' / '}</span>
                <span>{`Job #${target.id}`}</span>
            </div>
        </>
    );
}

const jobArrows = {
    first: { label: 'First job', icon: FirstIcon },
    previous: { label: 'Previous job', icon: PreviousIcon },
    next: { label: 'Next job', icon: NextIcon },
    last: { label: 'Last job', icon: LastIcon },
};

interface JobArrowProps {
    direction: keyof typeof jobArrows;
    link?: JobLink;
    actionLabel?: string;
    showPreview: boolean;
}

function JobArrow(props: Readonly<JobArrowProps>): JSX.Element {
    const {
        direction, link, actionLabel, showPreview,
    } = props;
    const { label, icon } = jobArrows[direction];
    const preview = link?.target ? renderJobPreview(link.target, actionLabel) : label;

    function handleClick(event: React.MouseEvent): void {
        const newTab = event.button === 1 || event.metaKey || event.ctrlKey || event.shiftKey;
        if (event.button > 1 || event.altKey || (newTab && link?.href)) return;
        event.preventDefault();
        link?.open(newTab);
    }

    return (
        <CVATTooltip
            title={showPreview && link ? preview : undefined}
            trigger={['hover', 'focus']}
            rootClassName='cvat-job-navigation-tooltip'
        >
            <Button
                type='text'
                href={link?.href}
                disabled={!link}
                aria-label={label}
                aria-description={actionLabel}
                icon={<Icon component={icon} />}
                onMouseEnter={showPreview ? link?.prepare : undefined}
                onFocus={link?.prepare}
                onClick={handleClick}
                onAuxClick={handleClick}
            />
        </CVATTooltip>
    );
}

function describeSorting(sort: string): string {
    return sort.split(',').map((field) => {
        const descending = field.startsWith('-');
        const label = getSortLabel(field, jobSortingFields) ?? field.replace(/^-/, '');
        return `${label} ${descending ? '↑' : '↓'}`;
    }).join(', ');
}

interface JobSortingProps {
    sort: string;
    visible: boolean;
    disabled: boolean;
    onVisibleChange(visible: boolean): void;
    onApplySorting(sort: string): void;
}

function JobSorting(props: Readonly<JobSortingProps>): JSX.Element {
    const {
        sort, visible, disabled, onVisibleChange, onApplySorting,
    } = props;
    const [draftSort, setDraftSort] = useState(sort);

    function handleOpenChange(open: boolean): void {
        if (open) setDraftSort(sort);
        onVisibleChange(open);
    }

    function applySorting(): void {
        onVisibleChange(false);
        onApplySorting(draftSort);
    }

    return (
        <Popover
            trigger='click'
            placement='bottomRight'
            fresh
            destroyTooltipOnHide
            open={visible}
            onOpenChange={handleOpenChange}
            title={(
                <Space>
                    <Text>Sort by</Text>
                    <Text type='secondary'>{describeSorting(draftSort)}</Text>
                </Space>
            )}
            content={visible && (
                <Space className='cvat-job-navigation-sorting' direction='vertical' align='end'>
                    <SortingComponent
                        inline
                        sortingFields={jobSortingFields}
                        defaultFields={sort.split(',')}
                        onApplySorting={(value) => setDraftSort(value ?? DEFAULT_JOB_SORT)}
                    />
                    <Button size='small' type='primary' onClick={applySorting}>Apply</Button>
                </Space>
            )}
        >
            <Button
                type='text'
                icon={<OrderedListOutlined />}
                disabled={disabled}
                aria-label='Sort jobs'
                aria-expanded={visible}
                title='Sort jobs'
            />
        </Popover>
    );
}

export default function JobNavigation({ job }: { job: Job | null }): JSX.Element | null {
    const navigation = useJobNavigation(job);
    const [openMenu, setOpenMenu] = useState<JobMenu>(null);
    const { progress } = navigation;
    if (!job && !progress) return null;

    let nextAction: string | undefined;
    if (navigation.next && progress?.position === null) {
        nextAction = progress.total === 1 ? 'Open matching job' : 'Open first matching job';
    }

    function handleKeyDown(event: React.KeyboardEvent): void {
        if (!openMenu) return;
        event.stopPropagation();
        if (event.key === 'Escape') setOpenMenu(null);
    }

    return (
        <div className='cvat-job-navigation' role='toolbar' aria-label='Job navigation' onKeyDown={handleKeyDown}>
            <div className='cvat-job-navigation-stepper'>
                <JobArrow direction='first' link={navigation.first} showPreview={!openMenu} />
                <JobArrow direction='previous' link={navigation.previous} showPreview={!openMenu} />
                <span className='cvat-job-navigation-status' role='status' aria-busy={navigation.loading}>
                    {formatProgress(progress, navigation.failed)}
                </span>
                <JobArrow direction='next' link={navigation.next} actionLabel={nextAction} showPreview={!openMenu} />
                <JobArrow direction='last' link={navigation.last} showPreview={!openMenu} />
            </div>
            <JobSorting
                sort={navigation.sort}
                disabled={!job}
                visible={openMenu === 'sort'}
                onVisibleChange={(visible) => setOpenMenu(visible ? 'sort' : null)}
                onApplySorting={navigation.applySorting}
            />
            <JobQueueFilter
                compact
                disabled={!job}
                value={navigation.filter}
                resetValue={navigation.taskFilter}
                builderVisible={openMenu === 'filter' || openMenu === 'recent'}
                recentVisible={openMenu === 'recent'}
                onBuilderVisibleChange={(visible) => setOpenMenu(visible ? 'filter' : null)}
                onRecentVisibleChange={(visible) => setOpenMenu(visible ? 'recent' : 'filter')}
                onApplyFilter={navigation.applyFilter}
            />
        </div>
    );
}
