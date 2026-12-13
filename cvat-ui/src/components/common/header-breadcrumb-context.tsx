// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, {
    createContext, useContext, useMemo, useState,
} from 'react';

interface HeaderBreadcrumbContextValue {
    breadcrumbTarget: HTMLDivElement | null;
    setBreadcrumbTarget: (target: HTMLDivElement | null) => void;
}

const HeaderBreadcrumbContext = createContext<HeaderBreadcrumbContextValue>({
    breadcrumbTarget: null,
    setBreadcrumbTarget: () => {},
});

export function HeaderBreadcrumbProvider({ children }: { children: JSX.Element }): JSX.Element {
    const [breadcrumbTarget, setBreadcrumbTarget] = useState<HTMLDivElement | null>(null);
    const value = useMemo(() => ({ breadcrumbTarget, setBreadcrumbTarget }), [breadcrumbTarget]);

    return <HeaderBreadcrumbContext.Provider value={value}>{children}</HeaderBreadcrumbContext.Provider>;
}

export function useHeaderBreadcrumb(): HeaderBreadcrumbContextValue {
    return useContext(HeaderBreadcrumbContext);
}
