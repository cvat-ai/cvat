// Copyright (C) 2021-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import type { KeyValueStorage } from 'cvat-core/src/key-value-storage';
import { Canvas3dController, Canvas3dControllerImpl } from './canvas3dController';
import {
    Canvas3dModel,
    Canvas3dModelImpl,
    Mode,
    DrawData,
    ViewType,
    MouseInteraction,
    CameraRayData,
    Configuration,
    GroupData,
    SplitData,
    MergeData,
} from './canvas3dModel';
import {
    Canvas3dView, Canvas3dViewImpl, ViewsDOM, CameraAction,
} from './canvas3dView';
import {
    cameraRayFromImagePoint, projectCuboid,
} from './geometry/camera-projection';
import { CUBOID_EDGES, CUBOID_FACES } from './cuboid';
import type { CameraCalibration, ProjectedPoint } from './geometry/camera-projection';
import type { Master } from './master';
import type { StoredGeometry } from './processed-pcd-store';

interface Canvas3d {
    html(): ViewsDOM;
    setup(frameData: any, objectStates: any[], sourceVersion?: string | null): void;
    isAbleToChangeFrame(): boolean;
    mode(): Mode;
    render(): void;
    cameraControl(action: CameraAction): void;
    draw(drawData: DrawData): void;
    cancel(): void;
    dragCanvas(enable: boolean): void;
    activate(clientID: number | null, attributeID?: number): void;
    configure(configuration: Configuration): void;
    fitCanvas(): void;
    fit(): void;
    focus(clientID: number): void;
    group(groupData: GroupData): void;
    merge(mergeData: MergeData): void;
    setCameraRays(cameraRays: CameraRayData[]): void;
    split(splitData: SplitData): void;
    destroy(): void;
}

class Canvas3dImpl implements Canvas3d {
    private readonly model: Canvas3dModel & Master;
    private readonly controller: Canvas3dController;
    private view: Canvas3dView;

    public constructor(processedPCDStorage: KeyValueStorage<StoredGeometry> | null = null) {
        this.model = new Canvas3dModelImpl();
        this.controller = new Canvas3dControllerImpl(this.model);
        this.view = new Canvas3dViewImpl(this.model, this.controller, processedPCDStorage);
    }

    public html(): ViewsDOM {
        return this.view.html();
    }

    public cameraControl(action: CameraAction): void {
        this.view.cameraControl(action);
    }

    public render(): void {
        this.view.render();
    }

    public draw(drawData: DrawData): void {
        this.model.draw(drawData);
    }

    public setup(frameData: any, objectStates: any[], sourceVersion: string | null = null): void {
        this.model.setup(frameData, objectStates, sourceVersion);
    }

    public mode(): Mode {
        return this.model.mode;
    }

    public group(groupData: GroupData): void {
        this.model.group(groupData);
    }

    public split(splitData: SplitData): void {
        this.model.split(splitData);
    }

    public merge(mergeData: MergeData): void {
        this.model.merge(mergeData);
    }

    public setCameraRays(cameraRays: CameraRayData[]): void {
        this.model.setCameraRays(cameraRays);
    }

    public isAbleToChangeFrame(): boolean {
        return this.model.isAbleToChangeFrame();
    }

    public cancel(): void {
        this.model.cancel();
    }

    public dragCanvas(enable: boolean): void {
        this.model.dragCanvas(enable);
    }

    public configure(configuration: Partial<Configuration>): void {
        this.model.configure(configuration);
    }

    public activate(clientID: number | null, attributeID: number | null = null): void {
        this.model.activate(typeof clientID === 'number' ? String(clientID) : null, attributeID);
    }

    public focus(clientID: number): void {
        this.view.focusObjectByClientId(clientID, true);
    }

    public fit(): void {
        this.model.fit();
    }

    public fitCanvas(): void {
        // in spite of 2D canvas, 3D version fits automatically when external container resized
        // so, nothing to do here, but keep the method to keep the same interface as 2D canvas
    }

    public destroy(): void {
        this.model.destroy();
    }
}

export {
    cameraRayFromImagePoint, CUBOID_EDGES, CUBOID_FACES, projectCuboid, Canvas3dImpl as Canvas3d,
    ViewType, MouseInteraction, CameraAction, Mode as CanvasMode,
};

export type {
    ViewsDOM, CameraCalibration, CameraRayData, ProjectedPoint,
};
