// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { useEffect, useLayoutEffect, useState } from 'react';
import { useHistory, useLocation } from 'react-router';

import notification from 'antd/lib/notification';

import type { Job } from 'cvat-core-wrapper';
import { useHeaderBreadcrumb } from 'components/common/header-breadcrumb-context';
import { DEFAULT_JOB_SORT } from 'components/jobs-page/jobs-filter-configuration';
import { excludeReplicasRule } from 'components/task-page/jobs-filter-configuration';
import {
    getJobAtPosition, getJobQueue, JobDestination, JobQueue,
} from './job-queue';

export type JobProgress = Pick<JobQueue, 'position' | 'total'>;

interface JobNavigationLocationState {
    jobFilter?: string | null;
    jobSort?: string;
    jobPage?: number;
    jobProgress?: JobProgress;
}

type Boundary = 'first' | 'last';

interface PendingJump {
    boundary: Boundary;
    newTab: boolean;
}

export interface JobLink {
    target?: JobDestination;
    href?: string;
    prepare?(): void;
    open(newTab?: boolean): void;
}

interface JobNavigation {
    first?: JobLink;
    last?: JobLink;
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
    const [lookup, setLookup] = useState<Boundary | null>(null);
    const [jump, setJump] = useState<PendingJump | null>(null);
    const [failed, setFailed] = useState(false);
    const { setAdjacentJobs } = useHeaderBreadcrumb();

    useLayoutEffect(() => {
        if (!queue) return undefined;
        const targets = [queue.first, queue.previous, queue.next, queue.last];
        setAdjacentJobs(targets.filter((target) => target !== undefined));
        return () => setAdjacentJobs([]);
    }, [queue, setAdjacentJobs]);

    useEffect(() => {
        if (id === undefined) return undefined;

        const controller = new AbortController();
        const { signal } = controller;
        setQueue(null);
        setLookup(null);
        setJump(null);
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

    const boundary = jump?.boundary ?? lookup;
    useEffect(() => {
        if (!queue || !boundary || queue[boundary]) return undefined;
        let active = true;
        const position = boundary === 'first' ? 1 : queue.total;
        getJobAtPosition(position, filter, sort).then((target) => {
            if (!active) return;
            if (target?.taskId == null) throw new Error('Job unavailable');
            setQueue({ ...queue, [boundary]: target });
            setLookup(null);
        }).catch(() => {
            if (!active) return;
            setLookup(null);
            setJump(null);
            notification.error({ message: 'Could not load the requested job' });
        });
        return () => { active = false; };
    }, [queue, boundary, filter, sort]);

    function getJobLink(target: JobDestination | undefined, position: number): JobLink | undefined {
        if (!queue || target?.taskId == null) return undefined;
        const href = `/tasks/${target.taskId}/jobs/${target.id}`;
        return {
            target,
            href,
            open: (newTab = false) => {
                if (newTab) {
                    window.open(href, '_blank', 'noopener,noreferrer');
                    return;
                }
                history.push(href, {
                    jobFilter: filter,
                    jobSort: sort,
                    jobPage: target.page,
                    jobProgress: { position, total: queue.total },
                });
            },
        };
    }

    function getBoundaryLink(edge: Boundary): JobLink | undefined {
        if (!queue?.total) return undefined;
        const position = edge === 'first' ? 1 : queue.total;
        if (queue.position === position) return undefined;
        if (queue[edge]) return getJobLink(queue[edge], position);
        return {
            prepare: () => setLookup(edge),
            open: (newTab = false) => setJump({ boundary: edge, newTab }),
        };
    }

    useEffect(() => {
        if (jump && queue?.[jump.boundary]) {
            setJump(null);
            getBoundaryLink(jump.boundary)?.open(jump.newTab);
        }
    }, [jump, queue]);

    const position = queue?.position ?? 0;
    return {
        first: getBoundaryLink('first'),
        previous: getJobLink(queue?.previous, position - 1),
        next: getJobLink(queue?.next, position + 1),
        last: getBoundaryLink('last'),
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
