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
import { useSelector } from 'react-redux';

import { registerComponentShortcuts } from 'actions/shortcuts-actions';
import { getCore, Job, ServerError } from 'cvat-core-wrapper';
import { CombinedState, JobsQuery } from 'reducers';
import { subKeyMap } from 'utils/component-subkeymap';
import { ShortcutScope } from 'utils/enums';
import { JobNavigationLocationState, jobsListRequest, TaskJobList } from 'utils/job-navigation';
import GlobalHotKeys, { keepNavigationKeys } from 'utils/mousetrap-react';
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

const componentShortcuts = {
    PREVIOUS_JOB: {
        name: 'Previous job',
        description: 'Open the previous job in the current job queue',
        sequences: ['shift+,'],
        scope: ShortcutScope.ANNOTATION_PAGE,
    },
    NEXT_JOB: {
        name: 'Next job',
        description: 'Open the next job in the current job queue',
        sequences: ['shift+.'],
        scope: ShortcutScope.ANNOTATION_PAGE,
    },
};

registerComponentShortcuts(componentShortcuts);

interface JobDestination {
    id: number;
    taskId: number | null;
    taskName?: string | null;
    projectName?: string | null;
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

function getTaskListQueue(jobId: number, list: TaskJobList): JobQueue {
    const { taskId, jobIds } = list;
    const index = jobIds.indexOf(jobId);
    const previous = jobIds[index - 1];
    const next = jobIds[index + 1];

    return {
        previous: previous === undefined ? undefined : { id: previous, taskId },
        next: next === undefined ? undefined : { id: next, taskId },
        total: jobIds.length,
        position: index < 0 ? null : index + 1,
    };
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

async function getJobsListQueue(jobId: number, query: JobsQuery): Promise<JobQueue> {
    const { page, pageSize, ...criteria } = query;
    const request = jobsListRequest(criteria);
    const getPage = (pageNumber: number): Promise<(Job[] & { count: number }) | null> => (
        core.jobs.get({ ...request, page: pageNumber, pageSize }).catch((error: unknown) => {
            if (pageNumber > 1 && error instanceof ServerError && error.code === 404) return null;
            throw error;
        })
    );

    const jobs = await getPage(page);
    const index = jobs?.findIndex((job) => job.id === jobId) ?? -1;
    if (!jobs || index === -1) {
        const rules = criteria.filter ? [JSON.parse(criteria.filter)] : [];
        const matching = await core.jobs.get({
            ...request,
            pageSize: 1,
            filter: JSON.stringify({ and: [...rules, { '==': [{ var: 'id' }, jobId] }] }),
        });
        if (!matching.length) {
            const firstPage = page === 1 && jobs ? jobs : await getPage(1);
            return { next: destination(firstPage?.[0], 1), total: firstPage?.count ?? 0, position: null };
        }

        // The job can move to another page after the list was opened.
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

async function loadJobQueue(
    jobId: number, filter: string | null, list: JobNavigationLocationState['jobList'],
): Promise<JobQueue> {
    if (!list) return getJobQueue(jobId, filter);
    if ('jobIds' in list) return getTaskListQueue(jobId, list);
    return getJobsListQueue(jobId, list);
}

function renderJobPreview(
    target: JobDestination | undefined, currentJob: Job, shortcut?: string, action?: string,
): JSX.Element | undefined {
    if (target?.taskId == null) return undefined;
    const parents = target.taskName === undefined && target.taskId === currentJob.taskId ? currentJob : target;
    const path = [parents.projectName, parents.taskName ?? `Task #${target.taskId}`, `Job #${target.id}`]
        .filter(Boolean).join(' / ');
    return (
        <>
            {action && <div>{action}</div>}
            {path}
            {shortcut && <div>{shortcut}</div>}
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
    const { keyMap, normalizedKeyMap } = useSelector((state: CombinedState) => state.shortcuts);
    const [builderVisible, setBuilderVisible] = useState(false);
    const [recentVisible, setRecentVisible] = useState(false);
    const [sortingVisible, setSortingVisible] = useState(false);
    const [queue, setQueue] = useState<JobQueue | null>(null);
    const [failed, setFailed] = useState(false);
    const { jobFilter, jobList } = location.state ?? {};
    const sort = jobList?.sort ?? (jobList ? '-id' : 'id');
    const [draftSort, setDraftSort] = useState<string | null>(sort);
    const {
        id, taskId, stage, state, assignee,
    } = job;
    const taskFilter = taskId === null ? null : JSON.stringify({
        and: [{ '==': [{ var: 'task_id' }, taskId] }, excludeReplicasRule],
    });
    const inheritedFilter = jobList ? jobList.filter : jobFilter;
    const filter = inheritedFilter === undefined ? taskFilter : inheritedFilter;

    useEffect(() => {
        let active = true;
        setQueue(null);
        setFailed(false);
        loadJobQueue(id, filter, jobList).then((result) => {
            if (active) setQueue(result);
        }).catch(() => {
            if (active) setFailed(true);
        });
        return () => { active = false; };
    }, [id, filter, jobList, stage, state, assignee]);

    function goToJob(jobDestination: JobDestination | undefined): void {
        if (jobDestination?.taskId != null) {
            const nextList = jobList && 'page' in jobList && jobDestination.page ?
                { ...jobList, page: jobDestination.page } : jobList;

            history.push({
                pathname: `/tasks/${jobDestination.taskId}/jobs/${jobDestination.id}`,
                state: nextList ? { jobList: nextList } : { jobFilter: filter },
            });
        }
    }

    function applyQueue(value: string | null, nextSort: string): void {
        const filterChanged = value !== filter;
        if (!filterChanged && nextSort === sort) return;

        setQueue(null);
        const search = !filterChanged && jobList && 'search' in jobList ? jobList.search : null;
        const nextList = jobList || nextSort !== 'id' ? {
            filter: value,
            sort: nextSort,
            search,
            page: 1,
            pageSize: jobList?.pageSize ?? DEFAULT_PAGE_SIZE,
        } : undefined;
        history.replace({ ...location, state: nextList ? { jobList: nextList } : { jobFilter: value } });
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

    let status = 'Loading jobs…';
    if (failed) status = 'Could not load jobs';
    else if (queue?.total === 1) status = '1/1';
    else if (queue?.position) status = `${queue.position} of ${queue.total}`;
    else if (queue) status = queue.total ? `${queue.total} matches` : 'No matches';

    const menuOpen = builderVisible || sortingVisible;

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
            {!menuOpen && (
                <GlobalHotKeys
                    keyMap={subKeyMap(componentShortcuts, keyMap)}
                    handlers={{
                        PREVIOUS_JOB: (event) => {
                            if (!event.repeat) goToJob(queue?.previous);
                        },
                        NEXT_JOB: (event) => {
                            if (!event.repeat) goToJob(queue?.next);
                        },
                    }}
                />
            )}
            <div className='cvat-job-navigation-stepper'>
                <CVATTooltip
                    title={menuOpen ? undefined : renderJobPreview(queue?.previous, job, normalizedKeyMap.PREVIOUS_JOB)}
                    trigger={['hover', 'focus']}
                    rootClassName='cvat-job-navigation-tooltip'
                >
                    <Button
                        type='text'
                        disabled={!queue?.previous}
                        aria-label='Previous job'
                        icon={<LeftOutlined />}
                        onClick={() => goToJob(queue?.previous)}
                    />
                </CVATTooltip>
                <span className='cvat-job-navigation-status' role='status'>{status}</span>
                <CVATTooltip
                    title={menuOpen ? undefined : renderJobPreview(
                        queue?.next,
                        job,
                        normalizedKeyMap.NEXT_JOB,
                        queue?.position === null ? 'Open first matching job' : undefined,
                    )}
                    trigger={['hover', 'focus']}
                    rootClassName='cvat-job-navigation-tooltip'
                >
                    <Button
                        type='text'
                        disabled={!queue?.next}
                        aria-label='Next job'
                        icon={<RightOutlined />}
                        onClick={() => goToJob(queue?.next)}
                    />
                </CVATTooltip>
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
