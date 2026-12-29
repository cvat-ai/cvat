// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, {
    createContext, useContext, useLayoutEffect, useRef, useState,
} from 'react';
import { createPortal } from 'react-dom';
import Breadcrumb from 'antd/lib/breadcrumb';
import { Link, useRouteMatch } from 'react-router-dom';
import { useSelector } from 'react-redux';

import type { CombinedState } from 'reducers';
import { DimensionType, Job, ProjectOrTaskOrJob } from 'cvat-core-wrapper';
import { formatTimeShort } from 'audio/utils/format-audio-time';
import CVATTooltip from './cvat-tooltip';
import {
    BreadcrumbJob, BreadcrumbResource, BreadcrumbTask, useHeaderBreadcrumb,
} from './header-breadcrumb-context';
import './resource-breadcrumb.scss';

export interface ResourceBreadcrumbItem {
    title: string;
    href?: string;
    truncate?: boolean;
    details?: string;
}

interface BreadcrumbExtension {
    title: string;
    parentHref: string;
    items?: ResourceBreadcrumbItem[];
}

type SetExtension = React.Dispatch<React.SetStateAction<BreadcrumbExtension | null>>;
const BreadcrumbExtensionContext = createContext<SetExtension | null>(null);

export function useBreadcrumbExtension(extension: BreadcrumbExtension): void {
    const setExtension = useContext(BreadcrumbExtensionContext);

    useLayoutEffect(() => {
        if (!setExtension) return undefined;
        setExtension(extension);
        return () => setExtension((current) => (current === extension ? null : current));
    }, [extension, setExtension]);
}

export function BreadcrumbScope({ active, children }: {
    active: boolean;
    children: React.ReactNode;
}): JSX.Element {
    const setExtension = useContext(BreadcrumbExtensionContext);
    return (
        <BreadcrumbExtensionContext.Provider value={active ? setExtension : null}>
            {children}
        </BreadcrumbExtensionContext.Provider>
    );
}

interface ResourceBreadcrumbProps {
    resource: BreadcrumbResource;
    section?: string;
    sectionParents?: ResourceBreadcrumbItem[];
    currentActions?: React.ReactNode;
}

function jobDetails(job: BreadcrumbJob): string {
    if (!(job instanceof Job)) return `Job #${job.id}`;

    const { startFrame, stopFrame } = job;
    const range = job.dimension === DimensionType.DIMENSION_1D ?
        `${formatTimeShort(startFrame / 1000)}–${formatTimeShort(stopFrame / 1000)}` :
        `Frames ${startFrame}–${stopFrame}`;
    const assignee = job.assignee ? `Assigned to ${job.assignee.username}` : null;
    return [range, `${job.stage} / ${job.state}`, assignee].filter(Boolean).join(' · ');
}

function resourceLabel(title: string, truncate?: boolean): React.ReactNode {
    return truncate ? <span className='cvat-resource-breadcrumb-name'>{title}</span> : title;
}

export default function ResourceBreadcrumb({
    resource, section, sectionParents = [], currentActions,
}: ResourceBreadcrumbProps): React.ReactPortal | null {
    const { breadcrumbTarget, setShowWorkspaceLinks, setActiveResource } = useHeaderBreadcrumb();
    const currentRef = useRef<HTMLSpanElement>(null);
    const isJob = 'taskId' in resource;
    const isProject = !('projectId' in resource);
    const hasProjectLink = !isProject && resource.projectId !== null && resource.projectName !== null;
    const isResourceDetailsPage = !isJob && !section && !sectionParents.length;
    const singleResourcePage = isResourceDetailsPage && !hasProjectLink;

    useLayoutEffect(() => {
        setActiveResource(resource);
        return () => setActiveResource(null);
    }, [resource, setActiveResource]);

    useLayoutEffect(() => {
        if (isResourceDetailsPage) setShowWorkspaceLinks(singleResourcePage);
    }, [isResourceDetailsPage, singleResourcePage, setShowWorkspaceLinks]);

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

    const parents: ResourceBreadcrumbItem[] = [];
    let resourcePath: string | null;
    const resourceTitle = isJob ? `Job #${resource.id}` : resource.name;
    const details = isJob ? jobDetails(resource) :
        `${isProject ? 'Project' : 'Task'} #${resource.id} · ${resourceTitle}`;

    if (hasProjectLink) {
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
        resourcePath = isProject ? `/projects/${resource.id}` : `/tasks/${resource.id}`;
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
        if (!href) return { key: title, title: label };

        const link = href.startsWith('#') ? <a href={href}>{label}</a> : <Link to={href}>{label}</Link>;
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

interface ResourceParams {
    id?: string;
    pid?: string;
    tid?: string;
    jid?: string;
}

function getBreadcrumbTask(resource: BreadcrumbResource, id: number): BreadcrumbTask | null {
    if (!('projectId' in resource)) return null;
    if (!('taskId' in resource)) return resource.id === id ? resource : null;
    if (resource.taskId !== id || resource.taskName === null) return null;
    return {
        id, name: resource.taskName, projectId: resource.projectId, projectName: resource.projectName,
    };
}

type BreadcrumbContentProps = Pick<ResourceBreadcrumbProps, 'section' | 'currentActions'>;

function PendingBreadcrumb(props: Readonly<BreadcrumbContentProps>): JSX.Element | null {
    const { path, params } = useRouteMatch<ResourceParams>();
    const { activeResource, adjacentJobs } = useHeaderBreadcrumb();
    const projectPage = path.startsWith('/projects/');
    const id = Number(params.jid ?? params.tid ?? params.pid ?? params.id);
    const taskId = Number(params.tid);
    const listed = useSelector((state: CombinedState) => {
        if (params.jid) return state.jobs.current.find((job) => job.id === id && job.taskId === taskId);
        if (projectPage) return state.projects.current.find((project) => project.id === id);
        return state.tasks.current.find((task) => task.id === id);
    });

    // Capture the matching part of the outgoing path before its page unmounts.
    const [resource] = useState<BreadcrumbResource | undefined>(() => {
        if (!activeResource) return listed;
        if (projectPage) {
            if (!('projectId' in activeResource)) return activeResource.id === id ? activeResource : listed;
            const { projectId, projectName } = activeResource;
            return projectId === id && projectName !== null ? { id, name: projectName } : listed;
        }
        if (!params.jid) return getBreadcrumbTask(activeResource, id) ?? listed;
        if ('taskId' in activeResource && activeResource.id === id && activeResource.taskId === taskId) {
            return activeResource;
        }
        const job = adjacentJobs.find((item) => item.id === id && item.taskId === taskId) ?? listed;
        if (job) return job;

        const task = getBreadcrumbTask(activeResource, taskId);
        if (!task) return undefined;
        return {
            id, taskId, taskName: task.name, projectId: task.projectId, projectName: task.projectName,
        };
    });

    return resource ? <ResourceBreadcrumb resource={resource} {...props} /> : null;
}

export function BreadcrumbWithFallback({ resource, ...props }: BreadcrumbContentProps & {
    resource?: BreadcrumbResource | null;
}): JSX.Element {
    const { url } = useRouteMatch();
    return resource ? <ResourceBreadcrumb resource={resource} {...props} /> :
        <PendingBreadcrumb key={url} {...props} />;
}

export function ResourcePageNavigation({
    resource, section, actions, loading, children,
}: {
    resource: ProjectOrTaskOrJob | null;
    section: string;
    actions?: React.ReactNode;
    loading?: boolean;
    children?: React.ReactNode;
}): JSX.Element {
    const [extension, setExtension] = useState<BreadcrumbExtension | null>(null);
    const title = extension?.title ?? section;
    const sectionParents = extension ? [
        { title: section, href: extension.parentHref },
        ...(extension.items ?? []),
    ] : [];

    return (
        <BreadcrumbExtensionContext.Provider value={setExtension}>
            <div className='cvat-resource-details-heading cvat-resource-page-navigation'>
                <div className='cvat-resource-details-heading-row'>
                    <div className='cvat-resource-details-breadcrumb'>
                        {resource && (
                            <ResourceBreadcrumb resource={resource} section={title} sectionParents={sectionParents} />
                        )}
                        {!resource && loading && <BreadcrumbWithFallback section={section} />}
                        <h1 className='cvat-resource-page-title'>{title}</h1>
                    </div>
                    {actions}
                </div>
            </div>
            {children}
        </BreadcrumbExtensionContext.Provider>
    );
}
