// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, {
    createContext, useContext, useEffect, useMemo, useState,
} from 'react';
import { RightOutlined } from '@ant-design/icons';
import Segmented from 'antd/lib/segmented';
import { useHistory, useLocation } from 'react-router';

import './navigation-design-preview.scss';

export enum HeaderLayout {
    BELOW = 'below',
    INLINE = 'inline',
    INLINE_LEFT = 'inline-left',
    SPLIT = 'split',
    BROWSE = 'browse',
    MENU_HEADER = 'menu-header',
    BACK_TO_LIST = 'back-to-list',
    SIDEBAR = 'sidebar',
}

export enum BreadcrumbSeparator {
    CHEVRON = 'chevron',
    SLASH = 'slash',
}

const previewParam = 'navigationPreview';
const previewToolbarParam = 'navigationPreviewToolbar';
const defaultLayout = HeaderLayout.BROWSE;
const layouts = [
    { label: 'Below', value: HeaderLayout.BELOW },
    { label: 'Inline', value: HeaderLayout.INLINE },
    { label: 'Inline left', value: HeaderLayout.INLINE_LEFT },
    { label: 'Split', value: HeaderLayout.SPLIT },
    { label: 'Browse', value: HeaderLayout.BROWSE },
    { label: 'Menu header', value: HeaderLayout.MENU_HEADER },
    { label: 'Back to list', value: HeaderLayout.BACK_TO_LIST },
    { label: 'Sidebar', value: HeaderLayout.SIDEBAR },
];
const separators = [
    { label: <RightOutlined aria-label='Chevron' />, title: 'Chevron', value: BreadcrumbSeparator.CHEVRON },
    { label: '/', title: 'Slash', value: BreadcrumbSeparator.SLASH },
];

interface NavigationDesign {
    layout: HeaderLayout;
    separator: BreadcrumbSeparator;
    setSeparator: (separator: BreadcrumbSeparator) => void;
    previewEnabled: boolean;
    breadcrumbTarget: HTMLDivElement | null;
    setBreadcrumbTarget: (target: HTMLDivElement | null) => void;
}

const NavigationDesignContext = createContext<NavigationDesign>({
    layout: defaultLayout,
    separator: BreadcrumbSeparator.SLASH,
    setSeparator: () => {},
    previewEnabled: false,
    breadcrumbTarget: null,
    setBreadcrumbTarget: () => {},
});

export function NavigationDesignProvider({ children }: { children: JSX.Element }): JSX.Element {
    const { search } = useLocation();
    const requested = new URLSearchParams(search).get(previewParam);
    const urlLayout = requested === null ? undefined :
        layouts.find(({ value }) => value === requested)?.value ?? defaultLayout;
    const [activeLayout, setActiveLayout] = useState(urlLayout);
    const [separator, setSeparator] = useState(BreadcrumbSeparator.SLASH);
    const [breadcrumbTarget, setBreadcrumbTarget] = useState<HTMLDivElement | null>(null);
    const layout = urlLayout ?? activeLayout;
    const design = useMemo(() => ({
        layout: layout ?? defaultLayout,
        separator,
        setSeparator,
        previewEnabled: layout !== undefined,
        breadcrumbTarget,
        setBreadcrumbTarget,
    }), [layout, separator, breadcrumbTarget]);

    useEffect(() => {
        if (urlLayout) setActiveLayout(urlLayout);
    }, [urlLayout]);

    return <NavigationDesignContext.Provider value={design}>{children}</NavigationDesignContext.Provider>;
}

export function useNavigationDesign(): NavigationDesign {
    return useContext(NavigationDesignContext);
}

export function NavigationDesignPreview(): JSX.Element | null {
    const history = useHistory();
    const location = useLocation();
    const {
        layout, separator, setSeparator, previewEnabled,
    } = useNavigationDesign();
    if (!previewEnabled || !new URLSearchParams(location.search).has(previewToolbarParam)) return null;

    return (
        <div
            className='cvat-navigation-preview-controls'
            role='toolbar'
            aria-label='Header preview'
            onKeyDown={(event) => event.stopPropagation()}
        >
            <span>Header layout</span>
            <Segmented
                aria-label='Header layout'
                size='small'
                options={layouts}
                value={layout}
                onChange={(value: HeaderLayout) => {
                    const params = new URLSearchParams(location.search);
                    params.set(previewParam, value);
                    history.replace({ ...location, hash: window.location.hash, search: `?${params}` });
                }}
            />
            <span>Separator</span>
            <Segmented
                aria-label='Breadcrumb separator'
                size='small'
                options={separators}
                value={separator}
                onChange={setSeparator}
            />
        </div>
    );
}
