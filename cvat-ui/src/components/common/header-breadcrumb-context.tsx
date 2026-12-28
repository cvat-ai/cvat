// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, {
    createContext, useContext, useMemo, useState,
} from 'react';

interface HeaderBreadcrumbContextValue {
    breadcrumbTarget: HTMLDivElement | null;
    setBreadcrumbTarget: (target: HTMLDivElement | null) => void;
    showWorkspaceLinks: boolean;
    setShowWorkspaceLinks: (visible: boolean) => void;
}

const HeaderBreadcrumbContext = createContext<HeaderBreadcrumbContextValue>({
    breadcrumbTarget: null,
    setBreadcrumbTarget: () => {},
    showWorkspaceLinks: true,
    setShowWorkspaceLinks: () => {},
});

export function HeaderBreadcrumbProvider({ children }: { children: JSX.Element }): JSX.Element {
    const [breadcrumbTarget, setBreadcrumbTarget] = useState<HTMLDivElement | null>(null);
    const [showWorkspaceLinks, setShowWorkspaceLinks] = useState(true);
    const value = useMemo(() => ({
        breadcrumbTarget,
        setBreadcrumbTarget,
        showWorkspaceLinks,
        setShowWorkspaceLinks,
    }), [breadcrumbTarget, showWorkspaceLinks]);

    return <HeaderBreadcrumbContext.Provider value={value}>{children}</HeaderBreadcrumbContext.Provider>;
}

export function useHeaderBreadcrumb(): HeaderBreadcrumbContextValue {
    return useContext(HeaderBreadcrumbContext);
}
