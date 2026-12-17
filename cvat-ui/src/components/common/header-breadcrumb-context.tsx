// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, {
    createContext, useContext, useMemo, useState,
} from 'react';

interface HeaderBreadcrumbContextValue {
    breadcrumbTarget: HTMLDivElement | null;
    setBreadcrumbTarget: (target: HTMLDivElement | null) => void;
    singleResourcePage: boolean;
    setSingleResourcePage: (visible: boolean) => void;
}

const HeaderBreadcrumbContext = createContext<HeaderBreadcrumbContextValue>({
    breadcrumbTarget: null,
    setBreadcrumbTarget: () => {},
    singleResourcePage: false,
    setSingleResourcePage: () => {},
});

export function HeaderBreadcrumbProvider({ children }: { children: JSX.Element }): JSX.Element {
    const [breadcrumbTarget, setBreadcrumbTarget] = useState<HTMLDivElement | null>(null);
    const [singleResourcePage, setSingleResourcePage] = useState(false);
    const value = useMemo(() => ({
        breadcrumbTarget,
        setBreadcrumbTarget,
        singleResourcePage,
        setSingleResourcePage,
    }), [breadcrumbTarget, singleResourcePage]);

    return <HeaderBreadcrumbContext.Provider value={value}>{children}</HeaderBreadcrumbContext.Provider>;
}

export function useHeaderBreadcrumb(): HeaderBreadcrumbContextValue {
    return useContext(HeaderBreadcrumbContext);
}
