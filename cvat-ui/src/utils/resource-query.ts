// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import type { Indexable } from 'reducers';

const listQueryKeys = ['filter', 'search', 'sort', 'page', 'pageSize'];

export function normalizeResourcePath(pathname: string): string {
    return pathname.replace(/\/+$/, '') || '/';
}

export function updateHistoryFromQuery(query: Indexable | URLSearchParams): string {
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
