// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import type { JobsQuery } from 'reducers';
import { filterNull, NonNullableProperties } from './filter-null';

export interface TaskJobList {
    taskId: number;
    jobIds: number[];
    filter: string;
    sort: string;
    pageSize: number;
}

export interface JobNavigationLocationState {
    jobFilter?: string | null;
    jobList?: JobsQuery | TaskJobList;
}

export function jobsListRequest(query: Partial<JobsQuery>): Partial<NonNullableProperties<JobsQuery>> {
    const { sort } = query;
    const stableSort = sort?.split(',').some((field) => field === 'id' || field === '-id') ?
        sort : [sort, '-id'].filter(Boolean).join(',');

    return filterNull({ ...query, sort: stableSort });
}
