// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, {
    createContext, useContext, useMemo, useState,
} from 'react';

import type { Job, Project, Task } from 'cvat-core-wrapper';

export type BreadcrumbJob = Pick<Job, 'id' | 'taskId' | 'taskName' | 'projectId' | 'projectName'>;
export type BreadcrumbTask = Pick<Task, 'id' | 'name' | 'projectId' | 'projectName'>;
export type BreadcrumbResource = Pick<Project, 'id' | 'name'> | BreadcrumbTask | BreadcrumbJob;

interface HeaderBreadcrumbContextValue {
    breadcrumbTarget: HTMLDivElement | null;
    setBreadcrumbTarget: (target: HTMLDivElement | null) => void;
    showWorkspaceLinks: boolean;
    setShowWorkspaceLinks: (visible: boolean) => void;
    adjacentJobs: readonly BreadcrumbJob[];
    setAdjacentJobs: (jobs: readonly BreadcrumbJob[]) => void;
    activeResource: BreadcrumbResource | null;
    setActiveResource: (resource: BreadcrumbResource | null) => void;
}

const HeaderBreadcrumbContext = createContext<HeaderBreadcrumbContextValue>({
    breadcrumbTarget: null,
    setBreadcrumbTarget: () => {},
    showWorkspaceLinks: true,
    setShowWorkspaceLinks: () => {},
    adjacentJobs: [],
    setAdjacentJobs: () => {},
    activeResource: null,
    setActiveResource: () => {},
});

export function HeaderBreadcrumbProvider({ children }: { children: JSX.Element }): JSX.Element {
    const [breadcrumbTarget, setBreadcrumbTarget] = useState<HTMLDivElement | null>(null);
    const [showWorkspaceLinks, setShowWorkspaceLinks] = useState(true);
    const [adjacentJobs, setAdjacentJobs] = useState<readonly BreadcrumbJob[]>([]);
    const [activeResource, setActiveResource] = useState<BreadcrumbResource | null>(null);
    const value = useMemo(() => ({
        breadcrumbTarget,
        setBreadcrumbTarget,
        showWorkspaceLinks,
        setShowWorkspaceLinks,
        adjacentJobs,
        setAdjacentJobs,
        activeResource,
        setActiveResource,
    }), [breadcrumbTarget, showWorkspaceLinks, adjacentJobs, activeResource]);

    return <HeaderBreadcrumbContext.Provider value={value}>{children}</HeaderBreadcrumbContext.Provider>;
}

export function useHeaderBreadcrumb(): HeaderBreadcrumbContextValue {
    return useContext(HeaderBreadcrumbContext);
}
