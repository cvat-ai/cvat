// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import type { PaginatedResource } from 'cvat-core/src/core-types';
import { getCore, Job, ServerError } from 'cvat-core-wrapper';
import type { BreadcrumbJob } from 'components/common/header-breadcrumb-context';

const core = getCore();
const PAGE_SIZE = 12;

// Match the maximum page size in cvat/settings/base.py when locating a job after sorting.
const LOOKUP_PAGE_SIZE = 500;

export interface JobDestination extends BreadcrumbJob {
    page?: number;
}

export interface JobQueue {
    first?: JobDestination;
    previous?: JobDestination;
    next?: JobDestination;
    last?: JobDestination;
    total: number;
    position: number | null;
}

interface JobQueueQuery {
    jobId: number;
    filter: string | null;
    sort: string;
    page: number;
    signal: AbortSignal;
}

function filterByJobId({ jobId, filter }: JobQueueQuery, operator: '<=' | '>=' | '<' | '>' | '=='): string {
    const rules = filter === null ? [] : [JSON.parse(filter)];
    return JSON.stringify({ and: [...rules, { [operator]: [{ var: 'id' }, jobId] }] });
}

async function getQueueById(query: JobQueueQuery): Promise<JobQueue> {
    const {
        jobId, filter, sort, signal,
    } = query;
    const ascending = sort === 'id';
    const [beforeOrAt, after] = await Promise.all([
        core.jobs.get({
            pageSize: 2,
            sort: ascending ? '-id' : 'id',
            filter: filterByJobId(query, ascending ? '<=' : '>='),
        }),
        core.jobs.get({
            pageSize: 1,
            sort,
            filter: filterByJobId(query, ascending ? '>' : '<'),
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

    signal.throwIfAborted();
    const first = beforeOrAt.count ? await core.jobs.get({
        pageSize: 1,
        sort,
        ...(filter === null ? {} : { filter }),
    }) : after;
    return { next: first[0], total, position: null };
}

function destination(job: Job | undefined, position: number): JobDestination | undefined {
    return job && {
        id: job.id,
        taskId: job.taskId,
        taskName: job.taskName,
        projectId: job.projectId,
        projectName: job.projectName,
        page: Math.ceil(position / PAGE_SIZE),
    };
}

type GetPage = (page: number, pageSize: number) => Promise<PaginatedResource<Job> | null>;

function getSortOrder(sort: string): string {
    return sort.split(',').some((field) => field === 'id' || field === '-id') ? sort : `${sort},-id`;
}

export async function getJobAtPosition(
    position: number, filter: string | null, sort: string,
): Promise<JobDestination | undefined> {
    const jobs = await core.jobs.get({
        page: position,
        pageSize: 1,
        sort: getSortOrder(sort),
        ...(filter === null ? {} : { filter }),
    });
    return destination(jobs[0], position);
}

async function findJobPage(query: JobQueueQuery, getPage: GetPage): Promise<{
    jobs: PaginatedResource<Job> | null;
    index: number;
    pageNumber: number;
    pageSize: number;
}> {
    const { jobId, page } = query;
    const jobs = await getPage(page, PAGE_SIZE);
    const index = jobs?.findIndex((job) => job.id === jobId) ?? -1;
    const initial = {
        jobs, index, pageNumber: page, pageSize: PAGE_SIZE,
    };
    if (jobs && (index !== -1 || jobs.count === jobs.length)) return initial;

    // Avoid scanning the queue if the current job no longer matches the filter.
    query.signal.throwIfAborted();
    const matching = await core.jobs.get({ pageSize: 1, filter: filterByJobId(query, '==') });
    if (!matching.length) return initial;

    for (let pageNumber = 1; ; pageNumber++) {
        const batch = await getPage(pageNumber, LOOKUP_PAGE_SIZE);
        if (!batch) return initial;
        const offset = batch.findIndex((job) => job.id === jobId);
        if (offset !== -1) {
            return {
                jobs: batch, index: offset, pageNumber, pageSize: LOOKUP_PAGE_SIZE,
            };
        }
        if (pageNumber * LOOKUP_PAGE_SIZE >= batch.count) return initial;
    }
}

async function getQueueByPage(query: JobQueueQuery): Promise<JobQueue> {
    const { sort, filter, signal } = query;
    const request = {
        sort: getSortOrder(sort),
        ...(filter === null ? {} : { filter }),
    };
    const getPage: GetPage = async (pageNumber, pageSize) => {
        signal.throwIfAborted();
        try {
            return await core.jobs.get({ ...request, page: pageNumber, pageSize });
        } catch (error) {
            if (pageNumber > 1 && error instanceof ServerError && error.code === 404) return null;
            throw error;
        }
    };

    const {
        jobs, index, pageNumber, pageSize,
    } = await findJobPage(query, getPage);
    if (!jobs || index === -1) {
        const firstPage = pageNumber === 1 && jobs ? jobs : await getPage(1, 1);
        const total = firstPage?.count ?? 0;
        return {
            next: destination(firstPage?.[0], 1),
            last: firstPage?.length === total ? destination(firstPage.at(-1), total) : undefined,
            total,
            position: null,
        };
    }

    const position = (pageNumber - 1) * pageSize + index + 1;
    const [before, after] = await Promise.all([
        index === 0 && pageNumber > 1 ? getPage(pageNumber - 1, pageSize) : null,
        index === jobs.length - 1 && position < jobs.count ? getPage(pageNumber + 1, pageSize) : null,
    ]);

    return {
        first: pageNumber === 1 ? destination(jobs[0], 1) : undefined,
        previous: destination(jobs[index - 1] ?? before?.at(-1), position - 1),
        next: destination(jobs[index + 1] ?? after?.[0], position + 1),
        last: pageNumber * pageSize >= jobs.count ? destination(jobs.at(-1), jobs.count) : undefined,
        total: jobs.count,
        position,
    };
}

export async function getJobQueue(query: JobQueueQuery): Promise<JobQueue> {
    const queue = query.sort === 'id' || query.sort === '-id' ?
        await getQueueById(query) : await getQueueByPage(query);
    if (queue.position === null) queue.first = queue.next;
    if (queue.position === 2) queue.first = queue.previous;
    if ((queue.position ?? 0) + 1 === queue.total) queue.last = queue.next;
    return queue;
}
