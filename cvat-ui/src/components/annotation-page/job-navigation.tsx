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

import { getCore, Job, ServerError } from 'cvat-core-wrapper';
import { keepNavigationKeys } from 'utils/mousetrap-react';
import { excludeReplicasRule } from 'components/task-page/jobs-filter-configuration';
import CVATTooltip from 'components/common/cvat-tooltip';
import { ResourceFilterHOC, SortingComponent } from 'components/resource-sorting-filtering';
import {
    config, jobSortingFields, localStorageRecentCapacity, localStorageRecentKeyword,
} from 'components/jobs-page/jobs-filter-configuration';

import './job-navigation.scss';

const core = getCore();
const JobQueueFilter = ResourceFilterHOC(config, localStorageRecentKeyword, localStorageRecentCapacity);
const DEFAULT_PAGE_SIZE = 12;

interface JobNavigationLocationState {
    jobFilter?: string | null;
    jobSort?: string;
    jobPage?: number;
    jobProgress?: { position: number; total: number };
}

interface JobDestination extends Pick<Job, 'id' | 'taskId' | 'taskName' | 'projectName'> {
    page?: number;
}

interface JobQueue {
    previous?: JobDestination;
    next?: JobDestination;
    total: number;
    position: number | null;
}

async function getJobQueue(jobId: number, filter: string | null): Promise<JobQueue> {
    const rules = filter === null ? [] : [JSON.parse(filter)];
    const [beforeOrAt, after] = await Promise.all([
        core.jobs.get({
            pageSize: 2,
            sort: '-id',
            filter: JSON.stringify({ and: [...rules, { '<=': [{ var: 'id' }, jobId] }] }),
        }),
        core.jobs.get({
            pageSize: 1,
            sort: 'id',
            filter: JSON.stringify({ and: [...rules, { '>': [{ var: 'id' }, jobId] }] }),
        }),
    ]);
    const total = beforeOrAt.count + after.count;
    if (beforeOrAt[0]?.id === jobId) {
        return {
            previous: beforeOrAt[1],
            next: after[0],
            total,
            position: beforeOrAt.count,
        };
    }

    const first = beforeOrAt.count ? await core.jobs.get({
        pageSize: 1,
        sort: 'id',
        ...(filter === null ? {} : { filter }),
    }) : after;
    return { next: first[0], total, position: null };
}

function destination(job: Job | undefined, page: number): JobDestination | undefined {
    return job && {
        id: job.id,
        taskId: job.taskId,
        taskName: job.taskName,
        projectName: job.projectName,
        page,
    };
}

async function getSortedJobQueue(jobId: number, filter: string | null, sort: string, page: number): Promise<JobQueue> {
    const pageSize = DEFAULT_PAGE_SIZE;
    const request = {
        sort: sort.split(',').some((field) => field === 'id' || field === '-id') ? sort : `${sort},-id`,
        ...(filter === null ? {} : { filter }),
    };
    const getPage = (pageNumber: number): Promise<(Job[] & { count: number }) | null> => (
        core.jobs.get({ ...request, page: pageNumber, pageSize }).catch((error: unknown) => {
            if (pageNumber > 1 && error instanceof ServerError && error.code === 404) return null;
            throw error;
        })
    );

    const jobs = await getPage(page);
    const index = jobs?.findIndex((job) => job.id === jobId) ?? -1;
    if (!jobs || index === -1) {
        const rules = filter === null ? [] : [JSON.parse(filter)];
        const matching = await core.jobs.get({
            ...request,
            pageSize: 1,
            filter: JSON.stringify({ and: [...rules, { '==': [{ var: 'id' }, jobId] }] }),
        });
        if (!matching.length) {
            const firstPage = page === 1 && jobs ? jobs : await getPage(1);
            return { next: destination(firstPage?.[0], 1), total: firstPage?.count ?? 0, position: null };
        }

        // Changing the sort order can move the current job to another page.
        const ordered = await core.jobs.get(request, true);
        const current = ordered.findIndex((job) => job.id === jobId);
        return {
            previous: destination(ordered[current - 1], Math.ceil(current / pageSize)),
            next: destination(ordered[current + 1], Math.ceil((current + 2) / pageSize)),
            total: ordered.count,
            position: current < 0 ? null : current + 1,
        };
    }

    const position = (page - 1) * pageSize + index + 1;
    const [before, after] = await Promise.all([
        index === 0 && page > 1 ? getPage(page - 1) : null,
        index === jobs.length - 1 && position < jobs.count ? getPage(page + 1) : null,
    ]);

    return {
        previous: destination(jobs[index - 1], page) ?? destination(before?.at(-1), page - 1),
        next: destination(jobs[index + 1], page) ?? destination(after?.[0], page + 1),
        total: jobs.count,
        position,
    };
}

function jobPath(target: JobDestination | undefined): string | undefined {
    return target?.taskId == null ? undefined : `/tasks/${target.taskId}/jobs/${target.id}`;
}

function renderJobPreview(target: JobDestination | undefined, action?: string): JSX.Element | undefined {
    if (target?.taskId == null) return undefined;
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
        const key = descending ? field.slice(1) : field;
        const label = jobSortingFields.find((name) => name.toLowerCase().replace(/\s/g, '_') === key) ?? key;
        return `${label} ${descending ? '↑' : '↓'}`;
    }).join(', ');
}

export default function JobNavigation({ job }: { job: Job }): JSX.Element {
    const history = useHistory<JobNavigationLocationState>();
    const location = useLocation<JobNavigationLocationState>();
    const [builderVisible, setBuilderVisible] = useState(false);
    const [recentVisible, setRecentVisible] = useState(false);
    const [sortingVisible, setSortingVisible] = useState(false);
    const [queue, setQueue] = useState<JobQueue | null>(null);
    const [failed, setFailed] = useState(false);
    const {
        jobFilter, jobSort: sort = 'id', jobPage: page = 1, jobProgress,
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
        const request = sort === 'id' ? getJobQueue(id, filter) : getSortedJobQueue(id, filter, sort, page);
        request.then((result) => {
            if (active) setQueue(result);
        }).catch(() => {
            if (active) setFailed(true);
        });
        return () => { active = false; };
    }, [id, filter, sort, page, stage, state, assignee]);

    function goToJob(direction: 'previous' | 'next'): void {
        const target = queue?.[direction];
        const pathname = jobPath(target);
        if (!queue || !target || !pathname) return;

        const position = queue.position === null ? 1 : queue.position + (direction === 'next' ? 1 : -1);
        history.push({
            pathname,
            state: {
                jobFilter: filter,
                jobSort: sort,
                jobPage: target.page,
                jobProgress: { position, total: queue.total },
            },
        });
    }

    function applyQueue(value: string | null, nextSort: string): void {
        if (value === filter && nextSort === sort) return;

        setQueue(null);
        history.replace({ ...location, state: { jobFilter: value, jobSort: nextSort } });
    }

    function showBuilder(visible: boolean): void {
        if (visible) setSortingVisible(false);
        else setRecentVisible(false);
        setBuilderVisible(visible);
    }

    function showSorting(visible: boolean): void {
        if (visible) {
            showBuilder(false);
            setDraftSort(sort);
        }
        setSortingVisible(visible);
    }

    const progress = queue ?? jobProgress;
    let status = 'Loading jobs…';
    if (failed) status = 'Could not load jobs';
    else if (progress?.total === 1) status = '1/1';
    else if (progress?.position) status = `${progress.position} of ${progress.total}`;
    else if (progress) status = progress.total ? `${progress.total} matches` : 'No matches';

    const menuOpen = builderVisible || sortingVisible;

    function renderJobArrow(direction: 'previous' | 'next'): JSX.Element {
        const target = queue?.[direction];
        const href = jobPath(target);
        const previous = direction === 'previous';
        const action = !previous && queue?.position === null ? 'Open first matching job' : undefined;
        return (
            <CVATTooltip
                title={menuOpen ? undefined : renderJobPreview(target, action)}
                trigger={['hover', 'focus']}
                rootClassName='cvat-job-navigation-tooltip'
            >
                <Button
                    type='text'
                    href={href}
                    disabled={!href}
                    aria-label={previous ? 'Previous job' : 'Next job'}
                    icon={previous ? <LeftOutlined /> : <RightOutlined />}
                    onClick={(event) => {
                        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
                            return;
                        }
                        event.preventDefault();
                        goToJob(direction);
                    }}
                    onKeyDown={(event) => {
                        if (event.key === ' ') {
                            event.preventDefault();
                            if (!event.repeat) goToJob(direction);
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
                    showBuilder(false);
                    setSortingVisible(false);
                } else if (menuOpen) {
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
                open={sortingVisible}
                onOpenChange={showSorting}
                title={(
                    <Space>
                        <Text>Sort by</Text>
                        <Text type='secondary'>{describeSorting(draftSort ?? 'id')}</Text>
                    </Space>
                )}
                content={sortingVisible && (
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
                                setSortingVisible(false);
                                applyQueue(filter, draftSort ?? 'id');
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
                    aria-expanded={sortingVisible}
                    title='Sort jobs'
                />
            </Popover>
            <JobQueueFilter
                compact
                value={filter}
                resetValue={taskFilter}
                builderVisible={builderVisible}
                recentVisible={recentVisible}
                onBuilderVisibleChange={showBuilder}
                onRecentVisibleChange={setRecentVisible}
                onApplyFilter={(value) => applyQueue(value, sort)}
            />
        </div>
    );
}
