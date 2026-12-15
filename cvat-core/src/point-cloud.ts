// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import PluginRegistry from './plugins';

export interface PointCloudProcessor<T, S> {
    run(blob: Blob): Promise<T>;
    serialize(result: T): S | null;
    deserialize(value: S): T | null;
}

export class PointCloud {
    constructor(
        public readonly blob: Blob,
        public readonly jobID: number,
        public readonly frameNumber: number,
        public readonly chunksUpdatedVersion: string,
    ) {}

    async process<T, S>(processor: PointCloudProcessor<T, S>): Promise<T> {
        return PluginRegistry.apiWrapper.call(this, PointCloud.prototype.process, processor);
    }
}

Object.defineProperty(PointCloud.prototype.process, 'implementation', {
    async value<T, S>(this: PointCloud, processor: PointCloudProcessor<T, S>): Promise<T> {
        return processor.run(this.blob);
    },
});
