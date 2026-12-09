// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import type { KeyValueStorage } from 'cvat-core/src/key-value-storage';

type ProcessedPCDStorageFactory = <T>(jobID: number) => KeyValueStorage<T>;

let factory: ProcessedPCDStorageFactory | null = null;

export function setProcessedPCDStorageFactory(value: ProcessedPCDStorageFactory | null): void {
    factory = value;
}

export function getProcessedPCDStorage<T>(jobID: number): KeyValueStorage<T> | null {
    return factory ? factory<T>(jobID) : null;
}
