// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useEffect, useState } from 'react';
import { LeftOutlined, OrderedListOutlined, RightOutlined } from '@ant-design/icons';
import Button from 'antd/lib/button';
import Popover from 'antd/lib/popover';
import Space from 'antd/lib/space';
import Text from 'antd/lib/typography/Text';
import { useHistory, useLocation } from 'react-router';

import type { Job } from 'cvat-core-wrapper';
import { keepNavigationKeys } from 'utils/mousetrap-react';
import { excludeReplicasRule } from 'components/task-page/jobs-filter-configuration';
import CVATTooltip from 'components/common/cvat-tooltip';
import { getSortLabel, ResourceFilterHOC, SortingComponent } from 'components/resource-sorting-filtering';
import {
    config, jobSortingFields, localStorageRecentCapacity, localStorageRecentKeyword,
} from 'components/jobs-page/jobs-filter-configuration';
import { getJobQueue, JobDestination, JobQueue } from './job-queue';

import './job-navigation.scss';

const DEFAULT_SORT = 'id';
const JobQueueFilter = ResourceFilterHOC(config, localStorageRecentKeyword, localStorageRecentCapacity);

type JobMenu = 'filter' | 'sort' | null;

interface JobNavigationLocationState {
    jobFilter?: string | null;
    jobSort?: string;
    jobPage?: number;
    jobProgress?: { position: number; total: number };
}

function renderJobPreview(target: JobDestination, action?: string): JSX.Element {
    const { projectName, taskName } = target;
    return (
        <>
            {action && <div>{action}</div>}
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

function describeSorting(sort: string): string {
    return sort.split(',').map((field) => {
        const descending = field.startsWith('-');
        const label = getSortLabel(field, jobSortingFields) ?? field.replace(/^-/, '');
        return `${label} ${descending ? '↑' : '↓'}`;
    }).join(', ');
}

export default function JobNavigation({ job }: { job: Job }): JSX.Element {
    const history = useHistory<JobNavigationLocationState>();
    const location = useLocation<JobNavigationLocationState>();
    const [openMenu, setOpenMenu] = useState<JobMenu>(null);
    const [recentVisible, setRecentVisible] = useState(false);
    const [queue, setQueue] = useState<JobQueue | null>(null);
    const [failed, setFailed] = useState(false);
    const {
        jobFilter, jobSort: sort = DEFAULT_SORT, jobPage: page = 1, jobProgress,
    } = location.state ?? {};
    const [draftSort, setDraftSort] = useState<string | null>(sort);
    const {
        id, taskId, stage, state, assignee,
    } = job;
    const taskFilter = taskId === null ? null : JSON.stringify({
        and: [{ '==': [{ var: 'task_id' }, taskId] }, excludeReplicasRule],
    });
    const filter = jobFilter === undefined ? taskFilter : jobFilter;

    useEffect(() => {
        let active = true;
        setQueue(null);
        setFailed(false);
        getJobQueue(id, filter, sort, page).then((result) => {
            if (active) setQueue(result);
        }).catch(() => {
            if (active) setFailed(true);
        });
        return () => { active = false; };
    }, [id, filter, sort, page, stage, state, assignee]);

    function updateQueue(nextFilter: string | null, nextSort: string): void {
        if (nextFilter === filter && nextSort === sort) return;

        setQueue(null);
        history.replace({ ...location, state: { jobFilter: nextFilter, jobSort: nextSort } });
    }

    function showMenu(menu: JobMenu): void {
        setRecentVisible(false);
        if (menu === 'sort') setDraftSort(sort);
        setOpenMenu(menu);
    }

    const progress = queue ?? jobProgress;
    let status = 'Loading jobs…';
    if (failed) status = 'Could not load jobs';
    else if (progress?.total === 1) status = '1/1';
    else if (progress?.position) status = `${progress.position} of ${progress.total}`;
    else if (progress) status = progress.total ? `${progress.total} matches` : 'No matches';

    function renderJobArrow(direction: 'previous' | 'next'): JSX.Element {
        const target = queue?.[direction];
        const href = target?.taskId == null ? undefined : `/tasks/${target.taskId}/jobs/${target.id}`;
        const isPrevious = direction === 'previous';
        const action = !isPrevious && queue?.position === null ? 'Open first matching job' : undefined;

        function goToJob(): void {
            if (!queue || !target || !href) return;
            const position = queue.position === null ? 1 : queue.position + (isPrevious ? -1 : 1);
            history.push(href, {
                jobFilter: filter,
                jobSort: sort,
                jobPage: target.page,
                jobProgress: { position, total: queue.total },
            });
        }

        return (
            <CVATTooltip
                title={!openMenu && target && href ? renderJobPreview(target, action) : undefined}
                trigger={['hover', 'focus']}
                rootClassName='cvat-job-navigation-tooltip'
            >
                <Button
                    type='text'
                    href={href}
                    disabled={!href}
                    aria-label={isPrevious ? 'Previous job' : 'Next job'}
                    icon={isPrevious ? <LeftOutlined /> : <RightOutlined />}
                    onClick={(event) => {
                        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
                            return;
                        }
                        event.preventDefault();
                        goToJob();
                    }}
                    onKeyDown={(event) => {
                        if (event.key === ' ') {
                            event.preventDefault();
                            if (!event.repeat) goToJob();
                        }
                    }}
                />
            </CVATTooltip>
        );
    }

    return (
        <div
            className='cvat-job-navigation'
            role='toolbar'
            aria-label='Job navigation'
            onKeyDown={(event) => {
                if (event.key === 'Escape') {
                    event.stopPropagation();
                    showMenu(null);
                } else if (openMenu) {
                    event.stopPropagation();
                } else {
                    keepNavigationKeys(event);
                }
            }}
        >
            <div className='cvat-job-navigation-stepper'>
                {renderJobArrow('previous')}
                <span className='cvat-job-navigation-status' role='status' aria-busy={!queue && !failed}>
                    {status}
                </span>
                {renderJobArrow('next')}
            </div>
            <Popover
                trigger='click'
                placement='bottomRight'
                fresh
                destroyTooltipOnHide
                open={openMenu === 'sort'}
                onOpenChange={(visible) => showMenu(visible ? 'sort' : null)}
                title={(
                    <Space>
                        <Text>Sort by</Text>
                        <Text type='secondary'>{describeSorting(draftSort ?? DEFAULT_SORT)}</Text>
                    </Space>
                )}
                content={openMenu === 'sort' && (
                    <Space className='cvat-job-navigation-sorting' direction='vertical' align='end'>
                        <SortingComponent
                            inline
                            sortingFields={jobSortingFields}
                            defaultFields={sort.split(',')}
                            onApplySorting={setDraftSort}
                        />
                        <Button
                            size='small'
                            type='primary'
                            onClick={() => {
                                showMenu(null);
                                updateQueue(filter, draftSort ?? DEFAULT_SORT);
                            }}
                        >
                            Apply
                        </Button>
                    </Space>
                )}
            >
                <Button
                    type='text'
                    icon={<OrderedListOutlined />}
                    aria-label='Sort jobs'
                    aria-expanded={openMenu === 'sort'}
                    title='Sort jobs'
                />
            </Popover>
            <JobQueueFilter
                compact
                value={filter}
                resetValue={taskFilter}
                builderVisible={openMenu === 'filter'}
                recentVisible={recentVisible}
                onBuilderVisibleChange={(visible) => showMenu(visible ? 'filter' : null)}
                onRecentVisibleChange={setRecentVisible}
                onApplyFilter={(value) => updateQueue(value, sort)}
            />
        </div>
    );
}
