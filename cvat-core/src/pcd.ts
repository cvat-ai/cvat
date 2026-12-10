// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import PluginRegistry from './plugins';

export interface PCDProcessor<T, S> {
    run(blob: Blob): Promise<T>;
    serialize(result: T): S | null;
    deserialize(value: S): T | null;
}

export class PCD {
    constructor(
        public readonly blob: Blob,
        public readonly jobID: number,
        public readonly frameNumber: number,
        public readonly sourceVersion: string,
    ) {}

    async process<T, S>(processor: PCDProcessor<T, S>): Promise<T> {
        return PluginRegistry.apiWrapper.call(this, PCD.prototype.process, processor);
    }
}

Object.defineProperty(PCD.prototype.process, 'implementation', {
    async value<T, S>(this: PCD, processor: PCDProcessor<T, S>): Promise<T> {
        return processor.run(this.blob);
    },
});
