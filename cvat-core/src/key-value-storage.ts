// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

export interface KeyValueStorage<T> {
    get(key: string): Promise<T | null>;
    set(key: string, value: T): Promise<void>;
}
