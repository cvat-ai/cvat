// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useEffect, useState } from 'react';
import { LeftOutlined, RightOutlined } from '@ant-design/icons';
import Button from 'antd/lib/button';
import { useHistory, useLocation } from 'react-router';

import { getCore, Job } from 'cvat-core-wrapper';
import { excludeReplicasRule } from 'components/task-page/jobs-filter-configuration';
import { ResourceFilterHOC } from 'components/resource-sorting-filtering';
import {
    config, localStorageRecentCapacity, localStorageRecentKeyword,
} from 'components/jobs-page/jobs-filter-configuration';

import './job-navigation.scss';

const core = getCore();
const JobQueueFilter = ResourceFilterHOC(config, localStorageRecentKeyword, localStorageRecentCapacity);

interface JobNavigationLocationState {
    jobFilter?: string | null;
}

interface JobQueue {
    previous?: Job;
    next?: Job;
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

export default function JobNavigation({ job }: { job: Job }): JSX.Element {
    const history = useHistory<JobNavigationLocationState>();
    const location = useLocation<JobNavigationLocationState>();
    const [builderVisible, setBuilderVisible] = useState(false);
    const [recentVisible, setRecentVisible] = useState(false);
    const [queue, setQueue] = useState<JobQueue | null>(null);
    const [failed, setFailed] = useState(false);
    const appliedFilter = location.state?.jobFilter;
    const {
        id, taskId, stage, state, assignee,
    } = job;
    const taskFilter = taskId === null ? null : JSON.stringify({
        and: [{ '==': [{ var: 'task_id' }, taskId] }, excludeReplicasRule],
    });
    const filter = appliedFilter === undefined ? taskFilter : appliedFilter;

    useEffect(() => {
        let active = true;
        setQueue(null);
        setFailed(false);
        getJobQueue(id, filter).then((result) => {
            if (active) setQueue(result);
        }).catch(() => {
            if (active) setFailed(true);
        });
        return () => { active = false; };
    }, [id, filter, stage, state, assignee]);

    function goToJob(destination: Job | undefined): void {
        if (destination?.taskId != null) {
            history.push({
                pathname: `/tasks/${destination.taskId}/jobs/${destination.id}`,
                state: { jobFilter: filter },
            });
        }
    }

    function applyFilter(value: string | null): void {
        setQueue(null);
        history.replace({ ...location, state: { ...location.state, jobFilter: value } });
    }

    function showBuilder(visible: boolean): void {
        setBuilderVisible(visible);
        if (!visible) setRecentVisible(false);
    }

    let status = 'Loading jobs…';
    if (failed) status = 'Could not load jobs';
    else if (queue?.total === 1) status = '1/1';
    else if (queue?.position) status = `${queue.position} of ${queue.total}`;
    else if (queue) status = queue.total ? `${queue.total} matches` : 'No matches';

    return (
        <div
            className='cvat-job-navigation'
            role='toolbar'
            aria-label='Job navigation'
            onKeyDown={(event) => {
                event.stopPropagation();
                if (event.key === 'Escape') showBuilder(false);
            }}
        >
            <div className='cvat-job-navigation-stepper'>
                <Button
                    type='text'
                    disabled={!queue?.previous}
                    aria-label='Previous job'
                    title='Previous job'
                    icon={<LeftOutlined />}
                    onClick={() => goToJob(queue?.previous)}
                />
                <span className='cvat-job-navigation-status' role='status'>{status}</span>
                <Button
                    type='text'
                    disabled={!queue?.next}
                    aria-label='Next job'
                    title={queue && queue.position === null ? 'Open first matching job' : 'Next job'}
                    icon={<RightOutlined />}
                    onClick={() => goToJob(queue?.next)}
                />
            </div>
            <JobQueueFilter
                compact
                value={filter}
                resetValue={taskFilter}
                builderVisible={builderVisible}
                recentVisible={recentVisible}
                onBuilderVisibleChange={showBuilder}
                onRecentVisibleChange={setRecentVisible}
                onApplyFilter={applyFilter}
            />
        </div>
    );
}
