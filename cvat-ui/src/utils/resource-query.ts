// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

export interface ResourceQuery {
    page: number;
    pageSize: number;
    filter?: string | null;
    search?: string | null;
    sort?: string | null;
}

const listQueryKeys = ['filter', 'search', 'sort', 'page', 'pageSize'] as const;

export function normalizeResourcePath(pathname: string): string {
    return pathname.replace(/\/+$/, '') || '/';
}

export function updateHistoryFromQuery(query: ResourceQuery | URLSearchParams): string {
    const params = new URLSearchParams();
    for (const key of listQueryKeys) {
        const value = query instanceof URLSearchParams ? query.get(key) : query[key];
        if (value) {
            params.set(key, String(value));
        }
    }

    const search = params.toString();
    return search ? `?${search}` : '';
}
