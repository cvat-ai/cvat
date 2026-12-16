// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, {
    createContext, useContext, useMemo, useState,
} from 'react';

interface HeaderBreadcrumbContextValue {
    breadcrumbTarget: HTMLDivElement | null;
    setBreadcrumbTarget: (target: HTMLDivElement | null) => void;
    singleResourceBreadcrumb: boolean;
    setSingleResourceBreadcrumb: (visible: boolean) => void;
}

const HeaderBreadcrumbContext = createContext<HeaderBreadcrumbContextValue>({
    breadcrumbTarget: null,
    setBreadcrumbTarget: () => {},
    singleResourceBreadcrumb: false,
    setSingleResourceBreadcrumb: () => {},
});

export function HeaderBreadcrumbProvider({ children }: { children: JSX.Element }): JSX.Element {
    const [breadcrumbTarget, setBreadcrumbTarget] = useState<HTMLDivElement | null>(null);
    const [singleResourceBreadcrumb, setSingleResourceBreadcrumb] = useState(false);
    const value = useMemo(() => ({
        breadcrumbTarget,
        setBreadcrumbTarget,
        singleResourceBreadcrumb,
        setSingleResourceBreadcrumb,
    }), [breadcrumbTarget, singleResourceBreadcrumb]);

    return <HeaderBreadcrumbContext.Provider value={value}>{children}</HeaderBreadcrumbContext.Provider>;
}

export function useHeaderBreadcrumb(): HeaderBreadcrumbContextValue {
    return useContext(HeaderBreadcrumbContext);
}
