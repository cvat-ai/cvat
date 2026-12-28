// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { useEffect, useLayoutEffect, useState } from 'react';
import { useHistory, useLocation } from 'react-router';

import type { Job } from 'cvat-core-wrapper';
import { useHeaderBreadcrumb } from 'components/common/header-breadcrumb-context';
import { DEFAULT_JOB_SORT } from 'components/jobs-page/jobs-filter-configuration';
import { excludeReplicasRule } from 'components/task-page/jobs-filter-configuration';
import { getJobQueue, JobDestination, JobQueue } from './job-queue';

export type JobProgress = Pick<JobQueue, 'position' | 'total'>;

interface JobNavigationLocationState {
    jobFilter?: string | null;
    jobSort?: string;
    jobPage?: number;
    jobProgress?: JobProgress;
}

export interface JobLink {
    target: JobDestination;
    href: string;
    open(): void;
}

interface JobNavigation {
    previous?: JobLink;
    next?: JobLink;
    progress?: JobProgress;
    failed: boolean;
    loading: boolean;
    taskFilter: string | null;
    filter: string | null;
    sort: string;
    applyFilter(filter: string | null): void;
    applySorting(sort: string): void;
}

function getTaskFilter(taskId: Job['taskId']): string | null {
    if (taskId === null) return null;
    return JSON.stringify({
        and: [{ '==': [{ var: 'task_id' }, taskId] }, excludeReplicasRule],
    });
}

export default function useJobNavigation(job: Job | null): JobNavigation {
    const history = useHistory<JobNavigationLocationState>();
    const location = useLocation<JobNavigationLocationState>();
    const {
        id, taskId, stage, state, assignee,
    } = job ?? {};
    const taskFilter = getTaskFilter(taskId ?? null);
    const {
        jobFilter: filter = taskFilter, jobSort: sort = DEFAULT_JOB_SORT, jobPage: page = 1, jobProgress,
    } = location.state ?? {};
    const [queue, setQueue] = useState<JobQueue | null>(null);
    const [failed, setFailed] = useState(false);
    const { setAdjacentJobs } = useHeaderBreadcrumb();

    useLayoutEffect(() => {
        if (!queue) return undefined;
        setAdjacentJobs([queue.previous, queue.next].filter((target) => target !== undefined));
        return () => setAdjacentJobs([]);
    }, [queue, setAdjacentJobs]);

    useEffect(() => {
        if (id === undefined) return undefined;

        const controller = new AbortController();
        const { signal } = controller;
        setQueue(null);
        setFailed(false);
        getJobQueue({
            jobId: id, filter, sort, page, signal,
        }).then((result) => {
            if (!signal.aborted) setQueue(result);
        }).catch(() => {
            if (!signal.aborted) setFailed(true);
        });
        return () => controller.abort();
    }, [id, filter, sort, page, stage, state, assignee]);

    function updateQueue(nextFilter: string | null, nextSort: string): void {
        if (nextFilter === filter && nextSort === sort) return;

        setQueue(null);
        history.replace({ ...location, state: { jobFilter: nextFilter, jobSort: nextSort } });
    }

    function getJobLink(direction: 'previous' | 'next'): JobLink | undefined {
        const target = queue?.[direction];
        if (!queue || target?.taskId == null) return undefined;

        const href = `/tasks/${target.taskId}/jobs/${target.id}`;
        const offset = direction === 'previous' ? -1 : 1;
        const position = queue.position === null ? 1 : queue.position + offset;
        return {
            target,
            href,
            open: () => history.push(href, {
                jobFilter: filter,
                jobSort: sort,
                jobPage: target.page,
                jobProgress: { position, total: queue.total },
            }),
        };
    }

    return {
        previous: getJobLink('previous'),
        next: getJobLink('next'),
        progress: queue ?? jobProgress,
        failed,
        loading: !queue && !failed,
        taskFilter,
        filter,
        sort,
        applyFilter: (value) => updateQueue(value, sort),
        applySorting: (value) => updateQueue(filter, value),
    };
}
