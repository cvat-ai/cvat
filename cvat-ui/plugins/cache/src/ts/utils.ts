// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { DatabaseStore, IsProtectedRecordCallback } from './indexed-storage';

const JOB_RELATED_STORES = [
    DatabaseStore.COMPRESSED_JOB_CHUNKS,
    DatabaseStore.CONTEXT_IMAGES,
    DatabaseStore.PROCESSED_PCDS,
];

export function extractJobIdFromKey(key: string): number | null {
    const match = key.match(/^(\d+)(_|$)/);
    if (match) {
        return parseInt(match[1], 10);
    }
    return null;
}

export function createProtectedJobRecordCallback(
    getProtectedJobIds: () => number[],
): IsProtectedRecordCallback {
    return (store, key): boolean => {
        if (!JOB_RELATED_STORES.includes(store)) {
            return false;
        }

        const protectedJobIds = getProtectedJobIds();
        if (protectedJobIds.length === 0) {
            return false;
        }

        const jobId = extractJobIdFromKey(key);
        if (jobId !== null) {
            return protectedJobIds.includes(jobId);
        }

        return false;
    };
}
