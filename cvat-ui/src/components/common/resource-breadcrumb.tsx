// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useLayoutEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import Breadcrumb from 'antd/lib/breadcrumb';
import { Link } from 'react-router-dom';

import {
    DimensionType, Job, Project, Task, ProjectOrTaskOrJob,
} from 'cvat-core-wrapper';
import { formatTimeShort } from 'audio/utils/format-audio-time';
import { useResourceListUrl } from 'utils/hooks';
import { keepNavigationKeys } from 'utils/mousetrap-react';
import CVATTooltip from './cvat-tooltip';
import { useHeaderBreadcrumb } from './header-breadcrumb-context';
import './resource-breadcrumb.scss';

interface ResourceBreadcrumbLink {
    title: string;
    href: string;
    truncate?: boolean;
    details?: string;
}

interface ResourceBreadcrumbProps {
    resource: ProjectOrTaskOrJob;
    section?: string;
    sectionParents?: ResourceBreadcrumbLink[];
    currentActions?: React.ReactNode;
}

function jobDetails(job: Job): string {
    const { startFrame, stopFrame } = job;
    const range = job.dimension === DimensionType.DIMENSION_1D ?
        `${formatTimeShort(startFrame / 1000)}–${formatTimeShort(stopFrame / 1000)}` :
        `Frames ${startFrame}–${stopFrame}`;
    const assignee = job.assignee ? `Assigned to ${job.assignee.username}` : null;
    return [range, `${job.stage} / ${job.state}`, assignee].filter(Boolean).join(' · ');
}

function resourceLabel(title: string, truncate?: boolean): React.ReactNode {
    return truncate ? (
        <span className='cvat-resource-breadcrumb-label'>
            <span className='cvat-resource-breadcrumb-name'>{title}</span>
        </span>
    ) : title;
}

export default function ResourceBreadcrumb({
    resource, section, sectionParents = [], currentActions,
}: ResourceBreadcrumbProps): React.ReactPortal | null {
    const getListUrl = useResourceListUrl();
    const { breadcrumbTarget, setSingleResourcePage } = useHeaderBreadcrumb();
    const currentRef = useRef<HTMLSpanElement>(null);
    const standaloneResource = resource instanceof Project || (resource instanceof Task && resource.projectId === null);
    const singleResourcePage = standaloneResource && !section && !sectionParents.length;

    useLayoutEffect(() => {
        if (!singleResourcePage) return undefined;
        setSingleResourcePage(true);
        return () => setSingleResourcePage(false);
    }, [singleResourcePage, setSingleResourcePage]);

    useLayoutEffect(() => {
        const trail = currentRef.current?.closest('nav');
        if (!trail) return undefined;
        const showCurrent = (): void => {
            trail.scrollLeft = trail.scrollWidth - trail.clientWidth;
        };
        showCurrent();
        const observer = new ResizeObserver(showCurrent);
        observer.observe(trail);
        return () => observer.disconnect();
    }, [breadcrumbTarget, resource, section, singleResourcePage]);

    if (!breadcrumbTarget || singleResourcePage) return null;

    const parents: ResourceBreadcrumbLink[] = [];
    let resourcePath: string | null;
    const isJob = resource instanceof Job;
    const resourceTitle = isJob ? `Job #${resource.id}` : resource.name;
    const details = isJob ? jobDetails(resource) :
        `${resource instanceof Task ? 'Task' : 'Project'} #${resource.id} · ${resourceTitle}`;

    if (!(resource instanceof Project) && resource.projectId !== null && resource.projectName !== null) {
        parents.push({
            title: resource.projectName,
            href: `/projects/${resource.projectId}`,
            truncate: true,
            details: `Project #${resource.projectId} · ${resource.projectName}`,
        });
    }

    if (isJob) {
        const { taskId, taskName } = resource;
        if (taskId !== null && taskName !== null) {
            parents.push({
                title: taskName,
                href: `/tasks/${taskId}`,
                truncate: true,
                details: `Task #${taskId} · ${taskName}`,
            });
        }
        resourcePath = taskId === null ? null : `/tasks/${taskId}/jobs/${resource.id}`;
    } else {
        resourcePath = resource instanceof Task ? `/tasks/${resource.id}` : `/projects/${resource.id}`;
    }

    if (section && resourcePath) {
        parents.push({
            title: resourceTitle, href: resourcePath, truncate: !isJob, details,
        });
    }
    parents.push(...sectionParents);

    const items = parents.map(({
        title, href, truncate, details: parentDetails,
    }) => {
        const label = resourceLabel(title, truncate);
        const link = href.startsWith('#') ? (
            <a href={href} onKeyDown={keepNavigationKeys}>{label}</a>
        ) : (
            <Link to={getListUrl(href)} onKeyDown={keepNavigationKeys}>{label}</Link>
        );
        return {
            key: href,
            title: parentDetails ? (
                <CVATTooltip
                    title={parentDetails}
                    trigger={['hover', 'focus']}
                    rootClassName='cvat-resource-breadcrumb-tooltip'
                >
                    {link}
                </CVATTooltip>
            ) : link,
        };
    });
    const currentLabel = section ? (
        <span className='cvat-resource-breadcrumb-section'>{section}</span>
    ) : resourceLabel(resourceTitle, !isJob);
    const currentItem = (
        <CVATTooltip
            title={section ?? details}
            trigger={['hover', 'focus']}
            rootClassName='cvat-resource-breadcrumb-tooltip'
        >
            {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Focus reveals resource details. */}
            <span aria-current='page' ref={currentRef} tabIndex={0}>
                {currentLabel}
            </span>
        </CVATTooltip>
    );

    return createPortal(
        <>
            <Breadcrumb
                aria-label='Breadcrumb'
                className='cvat-resource-breadcrumb'
                items={[...items, { key: 'current', title: currentItem }]}
                separator='/'
            />
            {currentActions}
        </>,
        breadcrumbTarget,
    );
}

export function ResourcePageNavigation({
    resource, section, sectionParents, actions,
}: {
    resource: ProjectOrTaskOrJob | null;
    section: string;
    sectionParents?: ResourceBreadcrumbLink[];
    actions?: React.ReactNode;
}): JSX.Element {
    return (
        <div className='cvat-resource-details-heading cvat-resource-page-navigation'>
            <div className='cvat-resource-details-heading-row'>
                <div className='cvat-resource-details-breadcrumb'>
                    {resource && (
                        <ResourceBreadcrumb resource={resource} section={section} sectionParents={sectionParents} />
                    )}
                    <h1 className='cvat-resource-page-title'>{section}</h1>
                </div>
                {actions}
            </div>
        </div>
    );
}
