// Copyright (C) 2021-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import * as THREE from 'three';
import { PCDLoader } from 'three/examples/jsm/loaders/PCDLoader';
import CameraControls from 'camera-controls';
import { Canvas3dController } from './canvas3dController';
import { Listener, Master } from './master';
import consts from './consts';
import {
    CameraRayData, Canvas3dModel, DrawData, Mode, Planes, UpdateReasons, ViewType,
} from './canvas3dModel';
import {
    createRotationHelper, removeRotationHelper,
    createCuboidEdges, removeCuboidEdges, CuboidModel, CuboidResize, cuboidCorners, cuboidToPoints,
    CUBOID_DEPTH_AXES, CUBOID_SIDE_PLANE_ANGLES,
} from './cuboid';
import { ObjectState, ObjectType } from '.';
import { ThickArrowHelper } from './thickArrowHelper';
import { disposeObject3D, disposeScene } from './utils';
import type { PointCloudPoints } from './utils';
import { deserializeGeometry, serializeGeometry } from './processed-pcd-store';
import {
    IssueCuboid, IssueCuboids, applyIssueCuboidStyle,
    focusTargetFromIssuePosition, isIssueCuboid, isIssuePoint,
} from './issueCuboid';

export type CuboidTransform = (points: number[], cloud: THREE.Points) => number[] | null;

const PERSPECTIVE_POINT_CLOUD_SIZE = 0.05;
const ORTHOGRAPHIC_POINT_CLOUD_SIZE = 0.5;

export interface Canvas3dView {
    html(): ViewsDOM;
    render(): void;
    cameraControl(action: CameraAction): void;
    focusObjectByClientId(clientID: number, animate?: boolean): void;
    transformCuboid(clientID: number, transform: CuboidTransform): void;
    setupIssueCuboids(regions: IssueCuboid[], activeID?: number | null): void;
    pickIssueCuboid(clientX: number, clientY: number, view: ViewType): number | null;
    beginIssueCuboidResize(clientX: number, clientY: number, view: ViewType): IssueCuboidResize | null;
    pick(clientX: number, clientY: number, view?: ViewType, cuboidIDs?: ReadonlySet<number>): PickResult | null;
    projectPosition(position: number[], view: ViewType, anchor?: 'center' | 'top'): [number, number] | null;
    highlight(clientIDs: number[], color: string | null): void;
    focusCuboids(clientIDs: number[]): void;
    focusPosition(position: number[]): void;
    focusOrthographicViews(target: OrthographicFocusTarget, options?: OrthographicFocusOptions): void;
    getView(): PerspectiveView | null;
    restoreView(view: PerspectiveView): void;
    movePosition(position: number[], view: ViewType, from: [number, number], to: [number, number]): number[] | null;
}

export interface OrthographicFocusTarget {
    center: THREE.Vector3Like;
    cuboid?: {
        rotation: THREE.Vector3Like;
        size: THREE.Vector3Like;
    };
}

export enum OrthographicFocusAlignment {
    VIEW = 'view',
    CUBOID = 'cuboid',
    CUBOID_POSITION = 'cuboid-position',
}

export interface OrthographicFocusOptions {
    preserveZoom?: boolean;
    preserveClipping?: boolean;
    alignment?: OrthographicFocusAlignment;
    skipView?: ViewType;
}

export interface PerspectiveView {
    position: [number, number, number];
    target: [number, number, number];
    up: [number, number, number];
    zoom: number;
}

export interface PickResult {
    position: number[];
    clientID: number | null;
}

export interface IssueCuboidResize {
    id: number;
    update: (clientX: number, clientY: number, position: number[]) => number[] | null;
}

export enum CameraAction {
    ROTATE_UP = 'rotate-up',
    ROTATE_DOWN = 'rotate-down',
    ROTATE_LEFT = 'rotate-left',
    ROTATE_RIGHT = 'rotate-right',
    MOVE_UP = 'move-up',
    MOVE_DOWN = 'move-down',
    MOVE_LEFT = 'move-left',
    MOVE_RIGHT = 'move-right',
    ZOOM_IN = 'zoom-in',
    ZOOM_OUT = 'zoom-out',
}

export type Views = {
    [key in ViewType]: RenderView;
};

export type ViewsDOM = {
    [key in ViewType]: HTMLCanvasElement;
};

export interface RenderView {
    renderer: THREE.WebGLRenderer;
    scene: THREE.Scene;
    camera?: THREE.PerspectiveCamera | THREE.OrthographicCamera;
    controls?: CameraControls;
    rayCaster?: {
        renderer: THREE.Raycaster;
        mouseVector: THREE.Vector2;
    };
}

interface DrawnObjectData {
    serverID: number | null;
    clientID: number;
    labelID: number;
    labelColor: string;
    points: number[];
    groupID: number | null;
    groupColor: string;
    color: string;
    occluded: boolean;
    outside: boolean;
    hidden: boolean;
    pinned: boolean;
    lock: boolean;
    updated: number;
}

interface SideViewsZoomMemory {
    serverID: number | null;
    [ViewType.TOP]: number | null;
    [ViewType.SIDE]: number | null;
    [ViewType.FRONT]: number | null;
}

const BOTTOM_VIEWS = [
    ViewType.TOP,
    ViewType.SIDE,
    ViewType.FRONT,
] as const;

const CUBOID_CAMERA_ROTATIONS = {
    [ViewType.TOP]: new THREE.Quaternion(),
    [ViewType.SIDE]: new THREE.Quaternion().setFromEuler(new THREE.Euler(...CUBOID_SIDE_PLANE_ANGLES)),
    [ViewType.FRONT]: new THREE.Quaternion().setFromRotationMatrix(
        new THREE.Matrix4().lookAt(new THREE.Vector3(1, 0, 0), new THREE.Vector3(), new THREE.Vector3(0, 0, 1)),
    ),
};

const CUBOID_CAMERA_DISTANCE_FACTOR = 2;

const ALL_VIEWS = [...BOTTOM_VIEWS, ViewType.PERSPECTIVE];

const RESIZE_CURSOR_CLASSES = [
    'cvat-canvas3d-cursor-ew-resize',
    'cvat-canvas3d-cursor-nwse-resize',
    'cvat-canvas3d-cursor-ns-resize',
    'cvat-canvas3d-cursor-nesw-resize',
];
const MOVE_CURSOR_CLASS = 'cvat-canvas3d-cursor-move';

function orthographicDragDelta(camera: THREE.Camera, from: THREE.Vector3, to: THREE.Vector3): THREE.Vector3 {
    const delta = to.clone().sub(from);
    // Keep an axis-aligned view's hidden coordinate exact despite small camera rotations from lookAt.
    const axis = camera.getWorldDirection(new THREE.Vector3()).toArray()
        .findIndex((direction) => Math.abs(direction) > 1 - 1e-6);
    if (axis !== -1) delta.setComponent(axis, 0);
    return delta;
}

function drawnDataFromState(state: ObjectState): DrawnObjectData {
    return {
        serverID: state.serverID,
        clientID: state.clientID,
        labelID: state.label.id,
        labelColor: state.label.color,
        groupID: state.group?.id || null,
        groupColor: state.group?.color || '#ffffff',
        points: [...state.points],
        color: state.color,
        hidden: state.hidden,
        lock: state.lock,
        occluded: state.occluded,
        outside: state.outside,
        pinned: state.pinned,
        updated: state.updated,
    };
}

export class Canvas3dViewImpl implements Canvas3dView, Listener {
    private controller: Canvas3dController;
    private views: Views;
    private clock: THREE.Clock;
    private speed: number;
    private cube: CuboidModel;
    private isPerspectiveBeingDragged: boolean;
    private activatedElementID: number | null;
    private isCtrlDown: boolean;
    private stateToBeSplitted: ObjectState | null;
    private statesToBeGrouped: ObjectState[];
    private statesToBeMerged: ObjectState[];
    private sceneBBox: THREE.Box3;
    private sideViewsZoomMemory: Record<number, SideViewsZoomMemory>;
    private model: Canvas3dModel & Master;
    private drawnObjects: Record<number, {
        data: DrawnObjectData;
        cuboid: CuboidModel;
    }>;
    private hoverNeedsUpdate: boolean;
    private cameraRayHelpers: ThickArrowHelper[];
    private roiMesh: THREE.Mesh | null = null;
    private issueCuboids: IssueCuboids | null = null;
    private activeIssueCuboidID: number | null = null;
    private highlightedIDs = new Set<number>();
    private highlightColor: string | null = null;

    public setupIssueCuboids(regions: IssueCuboid[], activeID: number | null = null): void {
        const previousID = this.activeIssueCuboidID;
        const activeRegion = regions.find(({ id, position }) => id === activeID && isIssueCuboid(position));
        this.activeIssueCuboidID = activeRegion?.id ?? null;
        if ((previousID === null) !== (this.activeIssueCuboidID === null)) {
            for (const { cuboid, data } of Object.values(this.drawnObjects)) {
                this.updateOrthographicCuboidVisibility(cuboid, data.clientID === this.activatedElementID);
            }
        }
        if (!this.issueCuboids && regions.length && this.hasPointCloud(ViewType.PERSPECTIVE)) {
            this.issueCuboids = new IssueCuboids(Object.fromEntries(
                Object.values(ViewType).map((view) => [view, this.views[view].scene]),
            ) as Record<ViewType, THREE.Scene>);
        }
        this.issueCuboids?.setup(regions, this.activeIssueCuboidID);
        const target = activeRegion && activeRegion.id !== previousID ?
            focusTargetFromIssuePosition(activeRegion.position) : null;
        if (target) {
            this.focusOrthographicViews(target, { alignment: OrthographicFocusAlignment.CUBOID });
        } else if (activeRegion?.resizable) {
            BOTTOM_VIEWS.forEach((view) => this.updateHelperPointsSize(view));
        }
    }

    private raycasterFromClientPoint(clientX: number, clientY: number, view: ViewType): {
        camera: THREE.OrthographicCamera | THREE.PerspectiveCamera;
        rect: DOMRect;
        raycaster: THREE.Raycaster;
        pointer: THREE.Vector2;
    } | null {
        const { camera, renderer } = this.views[view];
        const rect = renderer.domElement.getBoundingClientRect();
        if (!camera || !rect.width || !rect.height || clientX < rect.left || clientX > rect.right ||
            clientY < rect.top || clientY > rect.bottom) return null;

        const pointer = new THREE.Vector2(
            ((clientX - rect.left) / rect.width) * 2 - 1,
            1 - ((clientY - rect.top) / rect.height) * 2,
        );
        const raycaster = new THREE.Raycaster();
        raycaster.setFromCamera(pointer, camera);
        if (camera instanceof THREE.OrthographicCamera) {
            // Start at the near plane because orthographic views can show a slice behind the camera.
            raycaster.ray.origin.copy(new THREE.Vector3(pointer.x, pointer.y, -1).unproject(camera));
            raycaster.far = camera.far - camera.near;
        }
        return {
            camera, rect, raycaster, pointer,
        };
    }

    public pickIssueCuboid(clientX: number, clientY: number, view: ViewType): number | null {
        if (!this.issueCuboids) return null;
        const hitTest = this.raycasterFromClientPoint(clientX, clientY, view);
        if (!hitTest) return null;
        const { camera, raycaster } = hitTest;
        if (camera instanceof THREE.PerspectiveCamera) {
            raycaster.near = camera.near;
            raycaster.far = camera.far;
        }
        return this.issueCuboids.pick(raycaster, view, this.activeIssueCuboidID);
    }

    public beginIssueCuboidResize(clientX: number, clientY: number, view: ViewType): IssueCuboidResize | null {
        if (view === ViewType.PERSPECTIVE) return null;
        const id = this.activeIssueCuboidID;
        const cuboid = this.issueCuboids?.get(id);
        const hit = cuboid && this.raycasterFromClientPoint(clientX, clientY, view);
        const resize = hit && cuboid.beginResize(view, hit.raycaster);
        if (!resize) return null;

        return {
            id,
            update: (x, y, position) => {
                const pointer = this.raycasterFromClientPoint(x, y, view);
                const resized = pointer && resize(pointer.raycaster.ray);
                return resized ? [
                    ...resized.position.toArray(), ...position.slice(3, 6),
                    ...resized.scale.toArray(), ...position.slice(9),
                ] : null;
            },
        };
    }

    public pick(
        clientX: number, clientY: number, view: ViewType = ViewType.PERSPECTIVE, cuboidIDs?: ReadonlySet<number>,
    ): PickResult | null {
        const hitTest = this.raycasterFromClientPoint(clientX, clientY, view);
        if (!hitTest) return null;
        const { scene } = this.views[view];
        const {
            camera, rect, raycaster, pointer,
        } = hitTest;
        const cuboidHit = raycaster.intersectObjects(this.getAllVisibleCuboids(view, cuboidIDs), false).find((hit) => (
            Math.abs(hit.point.clone().project(camera).z) <= 1
        ));
        if (cuboidHit) {
            return {
                position: cuboidHit.point.toArray(),
                clientID: Number(cuboidHit.object.name),
            };
        }

        // Pick real cloud points, rather than inventing a depth for empty background.
        // Keep orthographic picking within five screen pixels at any zoom level.
        raycaster.params.Points.threshold = camera instanceof THREE.OrthographicCamera ?
            Math.max((camera.right - camera.left) / rect.width, (camera.top - camera.bottom) / rect.height) *
                (5 / camera.zoom) :
            Math.max(this.sceneBBox.getSize(new THREE.Vector3()).length() * 0.002, 0.01);
        const clouds = scene.children.filter((child) => child instanceof THREE.Points && child.visible);
        for (const pointHit of raycaster.intersectObjects(clouds, false)) {
            const cloud = pointHit.object as THREE.Points;
            const position = new THREE.Vector3().fromBufferAttribute(cloud.geometry.attributes.position, pointHit.index)
                .applyMatrix4(cloud.matrixWorld);
            const projected = position.clone().project(camera);
            // A world-space tolerance grows on screen when zooming in. Never select
            // a Perspective cloud point more than five screen pixels from the click.
            const withinPointer = view !== ViewType.PERSPECTIVE || Math.hypot(
                ((projected.x - pointer.x) * rect.width) / 2,
                ((projected.y - pointer.y) * rect.height) / 2,
            ) <= 5;
            if (withinPointer && Math.abs(projected.x) <= 1 && Math.abs(projected.y) <= 1 &&
                Math.abs(projected.z) <= 1) {
                return { position: position.toArray(), clientID: null };
            }
        }
        return null;
    }

    public projectPosition(
        position: number[], view: ViewType, anchor: 'center' | 'top' = 'center',
    ): [number, number] | null {
        const { camera, renderer } = this.views[view];
        const cuboid = isIssueCuboid(position);
        if (!camera || (!cuboid && !isIssuePoint(position))) return null;
        if (cuboid) {
            const corners = cuboidCorners(position);
            const frustum = new THREE.Frustum().setFromProjectionMatrix(
                new THREE.Matrix4().multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse),
            );
            // The orthographic panes show a depth slice around the selected annotation.
            // A cuboid's label and handles must disappear with its clipped volume.
            // Test the whole region so a partially visible cuboid keeps its label.
            if (frustum.planes.some((plane) => corners.every((corner) => plane.distanceToPoint(corner) < 0))) {
                return null;
            }
            if (anchor === 'top') {
                const bounds = new THREE.Box2();
                for (const corner of corners) {
                    const { x, y, z } = corner.project(camera);
                    if (!Number.isFinite(x) || !Number.isFinite(y) || z > 1 || z < -1) continue;
                    bounds.expandByPoint(new THREE.Vector2(x, y));
                }
                if (bounds.isEmpty()) return null;

                const { clientWidth, clientHeight } = renderer.domElement;
                return [
                    ((bounds.getCenter(new THREE.Vector2()).x + 1) / 2) * clientWidth,
                    ((1 - bounds.max.y) / 2) * clientHeight,
                ];
            }
        }
        const projected = new THREE.Vector3(...position.slice(0, 3)).project(camera);
        // Orthographic cloud views may be clipped to the selected cuboid's depth.
        // Review pins remain visible outside that slab so they can still be moved.
        if (Math.abs(projected.x) > 1 || Math.abs(projected.y) > 1 ||
            (view === ViewType.PERSPECTIVE && Math.abs(projected.z) > 1)) return null;
        return [
            ((projected.x + 1) / 2) * renderer.domElement.clientWidth,
            ((1 - projected.y) / 2) * renderer.domElement.clientHeight,
        ];
    }

    public focusCuboids(clientIDs: number[]): void {
        const points = clientIDs.map((id) => this.drawnObjects[id]?.data.points).filter(isIssueCuboid);
        if (!points.length) return;

        // Fit both objects in the primary cuboid's axes, including rotated Ground Truth boxes.
        const rotation = new THREE.Euler(...points[0].slice(3, 6));
        const inverse = new THREE.Quaternion().setFromEuler(rotation).invert();
        const corners = points.flatMap(cuboidCorners);
        const bounds = new THREE.Box3().setFromPoints(corners.map((corner) => corner.clone().applyQuaternion(inverse)));
        const center = bounds.getCenter(new THREE.Vector3()).applyEuler(rotation);
        const size = bounds.getSize(new THREE.Vector3());
        this.focusOrthographicViews({ center, cuboid: { rotation, size } }, {
            alignment: OrthographicFocusAlignment.CUBOID,
        });
        this.views.perspective.controls?.fitToSphere(new THREE.Sphere().setFromPoints(corners, center), true);
    }

    public highlight(clientIDs: number[], color: string | null): void {
        if (!clientIDs.length && !this.highlightedIDs.size) return;
        this.highlightedIDs = new Set(color ? clientIDs : []);
        this.highlightColor = color;
        for (const { cuboid, data } of Object.values(this.drawnObjects)) {
            this.updateCuboidAppearance(cuboid, data);
            this.updateOrthographicCuboidVisibility(cuboid, data.clientID === this.activatedElementID);
        }
    }

    public focusPosition(position: number[]): void {
        const target = focusTargetFromIssuePosition(position);
        if (!target) return;

        this.views.perspective.controls?.moveTo(target.center.x, target.center.y, target.center.z, true);
        this.focusOrthographicViews(target, { alignment: OrthographicFocusAlignment.CUBOID });
    }

    public focusOrthographicViews(
        { center, cuboid }: OrthographicFocusTarget,
        {
            preserveZoom = false, preserveClipping = false, alignment = OrthographicFocusAlignment.VIEW, skipView,
        }: OrthographicFocusOptions = {},
    ): void {
        const target = new THREE.Vector3().copy(center);
        const size = cuboid ? new THREE.Vector3().copy(cuboid.size) : null;
        const cuboidRotation = cuboid && alignment !== OrthographicFocusAlignment.VIEW ?
            new THREE.Quaternion().setFromEuler(
                new THREE.Euler(cuboid.rotation.x, cuboid.rotation.y, cuboid.rotation.z),
            ) : null;
        const corners = cuboid && !preserveZoom ? cuboidCorners([
            0, 0, 0,
            cuboid.rotation.x, cuboid.rotation.y, cuboid.rotation.z,
            cuboid.size.x, cuboid.size.y, cuboid.size.z,
        ]) : null;

        for (const view of BOTTOM_VIEWS) {
            const { camera } = this.views[view];
            if (view === skipView || !(camera instanceof THREE.OrthographicCamera)) continue;

            if (!size) {
                const { z } = target.clone().project(camera);
                const viewCenter = new THREE.Vector3(0, 0, z).unproject(camera);
                camera.position.add(target.clone().sub(viewCenter));
                camera.updateMatrixWorld();
                continue;
            }

            const distance = Math.max(2, Math.hypot(size.x, size.y, size.z));
            if (cuboidRotation) {
                const depthAxis = CUBOID_DEPTH_AXES[view];
                const offset = new THREE.Vector3().setComponent(
                    depthAxis, size.getComponent(depthAxis) * CUBOID_CAMERA_DISTANCE_FACTOR,
                );
                camera.position.copy(target).add(offset.applyQuaternion(cuboidRotation));

                if (alignment === OrthographicFocusAlignment.CUBOID) {
                    const orientation = cuboidRotation.clone().multiply(CUBOID_CAMERA_ROTATIONS[view]);
                    if (view === ViewType.SIDE) {
                        camera.lookAt(target);
                        camera.rotation.z = new THREE.Euler().setFromQuaternion(orientation).z;
                    } else {
                        camera.quaternion.copy(orientation);
                    }
                    camera.scale.setScalar(1);
                }
            } else {
                const direction = camera.getWorldDirection(new THREE.Vector3());
                camera.position.copy(target).addScaledVector(direction, -distance);
            }

            if (!preserveClipping) {
                camera.near = 0;
                camera.far = camera.position.distanceTo(target) + distance;
            }
            if (corners) {
                const right = new THREE.Vector3(1, 0, 0).applyQuaternion(camera.quaternion);
                const up = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion);
                const width = Math.max(...corners.map((corner) => corner.dot(right))) -
                    Math.min(...corners.map((corner) => corner.dot(right)));
                const height = Math.max(...corners.map((corner) => corner.dot(up))) -
                    Math.min(...corners.map((corner) => corner.dot(up)));
                camera.zoom = Math.min(
                    (camera.right - camera.left) / width, (camera.top - camera.bottom) / height,
                ) / 1.5;
                this.updateHelperPointsSize(view);
            }
            camera.updateProjectionMatrix();
            camera.updateMatrixWorld();
        }
    }

    public getView(): PerspectiveView | null {
        const { camera, controls } = this.views.perspective;
        if (!camera || !controls || controls.distance <= 0) return null;
        // Capture the rendered view, including any in-progress camera movement.
        // The public controls getters return the destination of a transition.
        const target = camera.position.clone().addScaledVector(
            camera.getWorldDirection(new THREE.Vector3()), controls.distance,
        );
        return {
            position: camera.position.toArray(),
            target: target.toArray(),
            up: camera.up.toArray(),
            zoom: camera.zoom,
        };
    }

    public restoreView(view: PerspectiveView): void {
        const { camera, controls } = this.views.perspective;
        if (!camera || !controls || !view ||
            ![view.position, view.target, view.up].every((vector) => (
                Array.isArray(vector) && vector.length === 3 && vector.every(Number.isFinite)
            )) || !Number.isFinite(view.zoom) || view.zoom <= 0 ||
            view.position.every((value, index) => value === view.target[index]) ||
            !view.up.some((value) => value)) return;
        camera.up.set(...view.up).normalize();
        controls.updateCameraUp();
        controls.setFocalOffset(0, 0, 0, false);
        controls.setLookAt(
            view.position[0], view.position[1], view.position[2],
            view.target[0], view.target[1], view.target[2], false,
        );
        controls.zoomTo(view.zoom, false);
        controls.update(0);
        camera.updateProjectionMatrix();
        camera.updateMatrixWorld();
    }

    public movePosition(
        position: number[], view: ViewType, from: [number, number], to: [number, number],
    ): number[] | null {
        const { camera, renderer } = this.views[view];
        const rect = renderer.domElement.getBoundingClientRect();
        if (view === ViewType.PERSPECTIVE || !camera || !rect.width || !rect.height ||
            (position.length !== 3 && !isIssueCuboid(position)) || !position.every(Number.isFinite)) return null;

        // Orthographic rays are parallel, so both pointers can be unprojected at the same depth.
        const toWorld = ([clientX, clientY]: [number, number]): THREE.Vector3 => new THREE.Vector3(
            ((clientX - rect.left) / rect.width) * 2 - 1,
            1 - ((clientY - rect.top) / rect.height) * 2,
            0,
        ).unproject(camera);
        const delta = orthographicDragDelta(camera, toWorld(from), toWorld(to));
        const moved = new THREE.Vector3(...position.slice(0, 3)).add(delta).toArray();
        return moved.every(Number.isFinite) ? [...moved, ...position.slice(3)] : null;
    }

    public focusObjectByClientId(clientID: number, animate: boolean = true): void {
        const cuboidModel = this.drawnObjects[clientID];
        if (cuboidModel) {
            this.fitObject(cuboidModel.cuboid, animate);
        }
    }

    private action: {
        translation: { origin: THREE.Vector3; pointerOrigin: THREE.Vector3 } | null;
        resize: CuboidResize | null;
        scan: any;
        rotation: any;
        detected: any;
    };

    private cameraSettings: {
        [key in ViewType]: {
            position: [number, number, number],
            lookAt: [number, number, number],
            up: [number, number, number],
        }
    };

    private get selectedCuboid(): CuboidModel | null {
        const { clientID } = this.model.data.activeElement;
        if (clientID !== null) {
            return this.drawnObjects[+clientID].cuboid || null;
        }

        return null;
    }

    private set mode(value: Mode) {
        this.controller.mode = value;
    }

    private get mode(): Mode {
        return this.controller.mode;
    }

    public constructor(
        model: Canvas3dModel & Master,
        controller: Canvas3dController,
    ) {
        this.controller = controller;
        this.clock = new THREE.Clock();
        this.speed = consts.MOVEMENT_FACTOR;
        this.cube = new CuboidModel('line', '#ffffff');
        this.stateToBeSplitted = null;
        this.statesToBeGrouped = [];
        this.statesToBeMerged = [];
        this.isPerspectiveBeingDragged = false;
        this.activatedElementID = null;
        this.sideViewsZoomMemory = {};
        this.drawnObjects = {};
        this.model = model;
        this.sceneBBox = new THREE.Box3();
        this.cameraSettings = {
            perspective: {
                position: [-15, 0, 8],
                lookAt: [10, 0, 0],
                up: [0, 0, 1],
            },
            top: {
                position: [0, 0, 8],
                lookAt: [0, 0, 0],
                up: [0, 1, 0],
            },
            side: {
                position: [0, -8, 0],
                lookAt: [0, 0, 0],
                up: [0, 0, 1],
            },
            front: {
                position: [8, 0, 0],
                lookAt: [0, 0, 0],
                up: [0, 0, 1],
            },
        };

        this.isCtrlDown = false;
        this.hoverNeedsUpdate = false;
        this.cameraRayHelpers = [];
        this.action = {
            scan: null,
            detected: false,
            translation: null,
            rotation: {
                status: false,
                helper: null,
                recentMouseVector: new THREE.Vector2(0, 0),
                screenInit: {
                    x: 0,
                    y: 0,
                },
                screenMove: {
                    x: 0,
                    y: 0,
                },
            },
            resize: null,
        };

        this.views = {
            perspective: {
                renderer: new THREE.WebGLRenderer({ antialias: true }),
                scene: new THREE.Scene(),
                rayCaster: {
                    renderer: new THREE.Raycaster(),
                    mouseVector: new THREE.Vector2(),
                },
            },
            top: {
                renderer: new THREE.WebGLRenderer({ antialias: true }),
                scene: new THREE.Scene(),
                rayCaster: {
                    renderer: new THREE.Raycaster(),
                    mouseVector: new THREE.Vector2(),
                },
            },
            side: {
                renderer: new THREE.WebGLRenderer({ antialias: true }),
                scene: new THREE.Scene(),
                rayCaster: {
                    renderer: new THREE.Raycaster(),
                    mouseVector: new THREE.Vector2(),
                },
            },
            front: {
                renderer: new THREE.WebGLRenderer({ antialias: true }),
                scene: new THREE.Scene(),
                rayCaster: {
                    renderer: new THREE.Raycaster(),
                    mouseVector: new THREE.Vector2(),
                },
            },
        };
        CameraControls.install({ THREE });

        const canvasPerspectiveView = this.views.perspective.renderer.domElement;
        const canvasTopView = this.views.top.renderer.domElement;
        const canvasSideView = this.views.side.renderer.domElement;
        const canvasFrontView = this.views.front.renderer.domElement;

        [
            [canvasPerspectiveView, this.views.perspective.scene],
            [canvasTopView, this.views.top.scene],
            [canvasSideView, this.views.side.scene],
            [canvasFrontView, this.views.front.scene],
        ].forEach(([view, scene]) => {
            Object.defineProperty(view, 'scene', {
                value: scene,
                enumerable: false,
                configurable: false,
                writable: false,
            });

            Object.defineProperty(view, 'getDrawnObjects', {
                value: () => Object.values(this.drawnObjects).map((object) => {
                    const { clientID } = object.data;
                    return {
                        ...object,
                        state: this.model.objects.find((_state: ObjectState) => _state.clientID === clientID),
                    };
                }),
                enumerable: false,
                configurable: false,
                writable: false,
            });

            Object.defineProperty(view, 'updatePosition', {
                value: (state: ObjectState, points: number[]) => {
                    this.dispatchEvent(
                        new CustomEvent('canvas.edited', {
                            bubbles: false,
                            cancelable: true,
                            detail: {
                                state,
                                points: [...points],
                            },
                        }),
                    );
                },
                enumerable: false,
                configurable: false,
                writable: false,
            });
        });

        canvasPerspectiveView.addEventListener('contextmenu', (e: MouseEvent): void => {
            if (this.model.data.activeElement.clientID !== null) {
                this.dispatchEvent(
                    new CustomEvent('canvas.contextmenu', {
                        bubbles: false,
                        cancelable: true,
                        detail: {
                            clientID: Number(this.model.data.activeElement.clientID),
                            clientX: e.clientX,
                            clientY: e.clientY,
                        },
                    }),
                );
            }
            if (this.model.mode === Mode.DRAW && e.ctrlKey && this.model.data.drawData.initialState) {
                const { position, rotation, scale } = this.cube.perspective;
                const points = cuboidToPoints(position, rotation, scale);
                const initState = this.model.data.drawData.initialState;
                this.dispatchEvent(
                    new CustomEvent('canvas.drawn', {
                        bubbles: false,
                        cancelable: true,
                        detail: {
                            state: {
                                shapeType: 'cuboid',
                                objectType: initState.objectType,
                                frame: this.model.data.imageID,
                                points,
                                attributes: { ...initState.attributes },
                                group: initState.group?.id || null,
                                label: initState.label,
                            },
                            continue: true,
                            duration: 0,
                        },
                    }),
                );
            }
        });

        canvasPerspectiveView.addEventListener('mousedown', this.onPerspectiveDrag);
        window.document.addEventListener('mouseup', () => {
            this.disablePerspectiveDragging();
            if (this.isPerspectiveBeingDragged && this.mode !== Mode.DRAG_CANVAS) {
                // call this body only of drag was activated inside the canvas, but not globally
                this.isPerspectiveBeingDragged = false;
            }
        });

        canvasTopView.addEventListener('mousedown', this.startAction.bind(this, ViewType.TOP));
        canvasSideView.addEventListener('mousedown', this.startAction.bind(this, ViewType.SIDE));
        canvasFrontView.addEventListener('mousedown', this.startAction.bind(this, ViewType.FRONT));

        canvasTopView.addEventListener('mousemove', this.moveAction.bind(this, 'top'));
        canvasSideView.addEventListener('mousemove', this.moveAction.bind(this, 'side'));
        canvasFrontView.addEventListener('mousemove', this.moveAction.bind(this, 'front'));

        canvasTopView.addEventListener('mouseup', this.completeActions.bind(this));
        canvasTopView.addEventListener('mouseleave', this.leaveEditView.bind(this, ViewType.TOP));
        canvasSideView.addEventListener('mouseup', this.completeActions.bind(this));
        canvasSideView.addEventListener('mouseleave', this.leaveEditView.bind(this, ViewType.SIDE));
        canvasFrontView.addEventListener('mouseup', this.completeActions.bind(this));
        canvasFrontView.addEventListener('mouseleave', this.leaveEditView.bind(this, ViewType.FRONT));

        canvasPerspectiveView.addEventListener('mousemove', (event: MouseEvent): void => {
            event.preventDefault();
            this.isCtrlDown = event.ctrlKey;
            if (this.mode === Mode.DRAG_CANVAS) return;
            const canvas = this.views.perspective.renderer.domElement;
            const rect = canvas.getBoundingClientRect();
            const { mouseVector } = this.views.perspective.rayCaster as { mouseVector: THREE.Vector2 };
            mouseVector.x = ((event.clientX - (canvas.offsetLeft + rect.left)) / canvas.clientWidth) * 2 - 1;
            mouseVector.y = -((event.clientY - (canvas.offsetTop + rect.top)) / canvas.clientHeight) * 2 + 1;
            this.hoverNeedsUpdate = true;
        });

        canvasPerspectiveView.addEventListener('click', (e: MouseEvent): void => {
            e.preventDefault();
            const selectionIsBlocked = ![Mode.GROUP, Mode.MERGE, Mode.SPLIT, Mode.IDLE].includes(this.mode) ||
                !this.views.perspective.rayCaster ||
                this.isPerspectiveBeingDragged;

            if (e.detail !== 1 || selectionIsBlocked) return;
            const { camera, rayCaster } = this.views.perspective;
            rayCaster.renderer.setFromCamera(rayCaster.mouseVector, camera);
            const intersects = rayCaster.renderer.intersectObjects(this.getAllVisibleCuboids(), false);
            const intersectionClientID = +(intersects[0]?.object?.name) || null;
            const objectState = Number.isInteger(intersectionClientID) ? this.model.objects
                .find((state: ObjectState) => state.clientID === intersectionClientID) : null;

            if (objectState) {
                this.dispatchEvent(
                    new CustomEvent('canvas.clicked', {
                        bubbles: false,
                        cancelable: true,
                        detail: {
                            clientID: intersectionClientID,
                        },
                    }),
                );
            }

            const handleClick = (targetList: ObjectState[]): void => {
                const objectStateIdx = targetList
                    .findIndex((state: ObjectState) => state.clientID === intersectionClientID);
                if (objectStateIdx !== -1) {
                    targetList.splice(objectStateIdx, 1);
                } else {
                    targetList.push(objectState);
                }

                this.drawnObjects[intersectionClientID].cuboid.setColor(this.receiveShapeColor(objectState));
            };

            if (objectState && this.mode === Mode.GROUP) {
                handleClick(this.statesToBeGrouped);
            } else if (objectState && this.mode === Mode.MERGE) {
                const [latest] = this.statesToBeMerged;
                const drawnStates = Object.keys(this.drawnObjects).map((key: string): number => +key);
                if (!latest ||
                    (latest &&
                        objectState.label.id === latest.label.id &&
                        objectState.shapeType === latest.shapeType &&
                        !this.statesToBeMerged.some((state) => drawnStates.includes(state.clientID)))
                ) {
                    handleClick(this.statesToBeMerged);
                }
            } else if (objectState?.objectType === ObjectType.TRACK && this.mode === Mode.SPLIT) {
                this.onSplitDone(objectState);
            } else if (this.mode === Mode.IDLE) {
                const intersectedClientID = intersects[0]?.object?.name || null;
                if (this.model.data.activeElement.clientID !== intersectedClientID) {
                    this.dispatchEvent(
                        new CustomEvent('canvas.selected', {
                            bubbles: false,
                            cancelable: true,
                            detail: {
                                clientID: typeof intersectedClientID === 'string' ? +intersectedClientID : null,
                            },
                        }),
                    );
                }
            }
        });

        canvasPerspectiveView.addEventListener('dblclick', (e: MouseEvent): void => {
            e.preventDefault();
            if (this.mode === Mode.SELECT_REGION) return;
            if (this.mode !== Mode.DRAW) {
                const { perspective: viewType } = this.views;
                viewType.rayCaster.renderer.setFromCamera(viewType.rayCaster.mouseVector, viewType.camera);
                const intersects = viewType.rayCaster.renderer.intersectObjects(this.getAllVisibleCuboids(), false);
                if (!intersects.length) {
                    this.fitCanvas(true);
                } else {
                    const clientID = intersects[0].object.name;
                    this.fitObject(this.drawnObjects[clientID].cuboid, true);

                    this.dispatchEvent(
                        new CustomEvent('canvas.doubleclicked', {
                            bubbles: false,
                            cancelable: true,
                            detail: {
                                clientID: Number(clientID),
                            },
                        }),
                    );
                }
                return;
            }

            this.controller.drawData.enabled = false;
            this.mode = Mode.IDLE;
            const { position, rotation, scale } = this.cube.perspective;
            const points = cuboidToPoints(position, rotation, scale);
            const initState = this.model.data.drawData.initialState;
            const { redraw, issueRegion } = this.model.data.drawData;
            if (issueRegion) {
                this.dispatchEvent(new CustomEvent('canvas.issueregiondrawn', { detail: { position: points } }));
            } else if (typeof redraw === 'number') {
                const state = this.model.objects
                    .find((object: ObjectState): boolean => object.clientID === redraw);
                const { cuboid } = this.drawnObjects[redraw];
                cuboid.perspective.visible = true;

                this.dispatchEvent(
                    new CustomEvent('canvas.edited', {
                        bubbles: false,
                        cancelable: true,
                        detail: {
                            state,
                            points,
                        },
                    }),
                );
            } else {
                this.dispatchEvent(
                    new CustomEvent('canvas.drawn', {
                        bubbles: false,
                        cancelable: true,
                        detail: {
                            state: {
                                shapeType: 'cuboid',
                                frame: this.model.data.imageID,
                                points,
                                ...(initState ? {
                                    attributes: { ...initState.attributes },
                                    group: initState.group?.id || null,
                                    label: initState.label,
                                    shapeType: initState.shapeType,
                                    objectType: initState.objectType,
                                } : {}),
                            },
                            duration: 0,
                        },
                    }),
                );
            }

            this.views[ViewType.PERSPECTIVE].scene.children[0].remove(this.cube.perspective);
            if (issueRegion) this.cube.dispose();
            this.dispatchEvent(new CustomEvent('canvas.canceled'));
        });

        this.mode = Mode.IDLE;

        Object.keys(this.views).forEach((view: string): void => {
            this.views[view as keyof Views].scene.background = new THREE.Color(0x000000);
        });

        const viewSize = consts.ORTHO_FRUSTUM_HEIGHT;
        const height = window.innerHeight;
        const width = window.innerWidth;
        const aspectRatio = window.innerWidth / window.innerHeight;

        // setting up the camera and adding it in the scene
        this.views.perspective.camera = new THREE.PerspectiveCamera(50, aspectRatio, 0.1, 500);
        this.views.top.camera = new THREE.OrthographicCamera(
            (-aspectRatio * viewSize) / 2 - 2,
            (aspectRatio * viewSize) / 2 + 2,
            viewSize / 2 + 2,
            -viewSize / 2 - 2,
            -50,
            50,
        );
        this.views.side.camera = new THREE.OrthographicCamera(
            (-aspectRatio * viewSize) / 2,
            (aspectRatio * viewSize) / 2,
            viewSize / 2,
            -viewSize / 2,
            -50,
            50,
        );
        this.views.front.camera = new THREE.OrthographicCamera(
            (-aspectRatio * viewSize) / 2,
            (aspectRatio * viewSize) / 2,
            viewSize / 2,
            -viewSize / 2,
            -50,
            50,
        );

        for (const cameraType of ALL_VIEWS) {
            this.views[cameraType].camera.position.set(...this.cameraSettings[cameraType].position);
            this.views[cameraType].camera.up.set(...this.cameraSettings[cameraType].up);
            this.views[cameraType].camera.lookAt(...this.cameraSettings[cameraType].lookAt);
            this.views[cameraType].camera.name = `camera${cameraType[0].toUpperCase()}${cameraType.slice(1)}`;
        }

        Object.keys(this.views).forEach((view: string): void => {
            const viewType = this.views[view as keyof Views];
            if (viewType.camera) {
                viewType.renderer.setSize(width, height);
                if (view !== ViewType.PERSPECTIVE) {
                    viewType.controls = new CameraControls(viewType.camera, viewType.renderer.domElement);
                    viewType.controls.mouseButtons.left = CameraControls.ACTION.NONE;
                    viewType.controls.mouseButtons.right = CameraControls.ACTION.NONE;
                } else {
                    viewType.controls = new CameraControls(viewType.camera, viewType.renderer.domElement);
                    viewType.controls.mouseButtons.left = CameraControls.ACTION.NONE;
                    viewType.controls.mouseButtons.right = CameraControls.ACTION.NONE;
                    viewType.controls.touches.one = CameraControls.ACTION.NONE;
                    viewType.controls.touches.two = CameraControls.ACTION.NONE;
                    viewType.controls.touches.three = CameraControls.ACTION.NONE;
                }
                viewType.controls.minDistance = consts.MIN_DISTANCE;
                viewType.controls.maxDistance = consts.MAX_DISTANCE;
            }
        });
        this.views.top.controls.enabled = false;
        this.views.side.controls.enabled = false;
        this.views.front.controls.enabled = false;

        BOTTOM_VIEWS.forEach((view: ViewType): void => {
            this.views[view].renderer.domElement.addEventListener(
                'wheel',
                (event: WheelEvent): void => {
                    event.preventDefault();
                    const { camera } = this.views[view];

                    // Adaptive zoom algorithm from 2D canvas
                    const basicZoomCoef = 6 / 5;
                    const adjustCoef = 1 / 100;
                    const scaleFactor = basicZoomCoef ** (-event.deltaY * adjustCoef);
                    camera.zoom = Math.min(
                        Math.max(
                            camera.zoom * scaleFactor,
                            consts.SIDE_VIEWS_MIN_ZOOM,
                        ), consts.SIDE_VIEWS_MAX_ZOOM,
                    );

                    if (this.activatedElementID) {
                        // try to remember applied zoom level per each object
                        // also save serverID to be able to track case when objects are reloaded
                        // (e.g. annotations uploaded), in this rare case zoom memory should be reset
                        if (!this.sideViewsZoomMemory[this.activatedElementID]) {
                            this.sideViewsZoomMemory[this.activatedElementID] = {
                                serverID: null,
                                top: null,
                                side: null,
                                front: null,
                            };
                        }

                        this.sideViewsZoomMemory[this.activatedElementID].serverID =
                            this.drawnObjects[this.activatedElementID].data.serverID;
                        this.sideViewsZoomMemory[this.activatedElementID][view] = camera.zoom;
                    }

                    // after changing zoom, need to recalculate control points size
                    this.updateHelperPointsSize(view);
                },
                { passive: false },
            );
        });

        model.subscribe(this);
    }

    private fitObject(object: CuboidModel, animate: boolean = false): void {
        const camera = this.views.perspective.camera as THREE.PerspectiveCamera;
        const mesh = object.perspective as THREE.Mesh;
        const geom = mesh.geometry as THREE.BufferGeometry;
        if (!geom.boundingBox) {
            geom.computeBoundingBox();
        }

        // 1) Collect 8 corners of the local bounding box (base geometry 0.5 cube)
        const bb = geom.boundingBox!;
        const cornersLocal: THREE.Vector3[] = [
            new THREE.Vector3(bb.min.x, bb.min.y, bb.min.z),
            new THREE.Vector3(bb.min.x, bb.min.y, bb.max.z),
            new THREE.Vector3(bb.min.x, bb.max.y, bb.min.z),
            new THREE.Vector3(bb.min.x, bb.max.y, bb.max.z),
            new THREE.Vector3(bb.max.x, bb.min.y, bb.min.z),
            new THREE.Vector3(bb.max.x, bb.min.y, bb.max.z),
            new THREE.Vector3(bb.max.x, bb.max.y, bb.min.z),
            new THREE.Vector3(bb.max.x, bb.max.y, bb.max.z),
        ];

        // 2) Transform corners to world space (includes scale/rotation/translation)
        const worldCorners: THREE.Vector3[] = cornersLocal.map((v) => mesh.localToWorld(v.clone()));

        // 3) Build camera basis in world
        const forward = new THREE.Vector3();
        camera.getWorldDirection(forward).normalize();
        const up = camera.up.clone().normalize();
        const right = new THREE.Vector3().crossVectors(forward, up).normalize();
        up.copy(new THREE.Vector3().crossVectors(right, forward).normalize());

        // 4) Project corners onto right/up to get world extents independent of current distance
        let minU = +Infinity;
        let maxU = -Infinity;
        let minV = +Infinity;
        let maxV = -Infinity;
        for (const c of worldCorners) {
            const u = c.dot(right);
            const v = c.dot(up);
            if (u < minU) minU = u;
            if (u > maxU) maxU = u;
            if (v < minV) minV = v;
            if (v > maxV) maxV = v;
        }
        const widthWorld = maxU - minU;
        const heightWorld = maxV - minV;

        // 5) Compute required distance to fit both width and height within FOV and aspect
        const vFov = THREE.MathUtils.degToRad(camera.fov);
        const hFov = 2 * Math.atan(Math.tan(vFov / 2) * camera.aspect);
        const distByHeight = (heightWorld / 2) / Math.tan(vFov / 2);
        const distByWidth = (widthWorld / 2) / Math.tan(hFov / 2);
        const distance = Math.max(distByHeight, distByWidth);

        // 6) Center of geometry box in world
        const centerLocal = bb.getCenter(new THREE.Vector3());
        const center = mesh.localToWorld(centerLocal);

        // 7) Move along forward and look at center
        const margin = 1.5;
        const targetPosition = center.clone().sub(forward.multiplyScalar(distance * margin));
        this.views.perspective.controls.setLookAt(
            targetPosition.x,
            targetPosition.y,
            targetPosition.z,
            center.x,
            center.y,
            center.z,
            animate,
        );
    }

    private fitCanvas(animation: boolean): void {
        const [x, y, z] = this.cameraSettings.perspective.lookAt;
        this.positionAllViews(x, y, z, animation);
        this.updateCameraFrustumPlane();
    }

    private getDefaultSideViewZoom(viewType: ViewType, target: THREE.Vector3): number {
        const { camera, renderer } = this.views[viewType];
        if (this.sceneBBox.isEmpty() || !(camera instanceof THREE.OrthographicCamera)) {
            return consts.SIDE_VIEWS_MIN_ZOOM;
        }

        const targetRelativeSceneSize = new THREE.Vector3(
            2 * Math.max(
                Math.abs(this.sceneBBox.min.x - target.x),
                Math.abs(this.sceneBBox.max.x - target.x),
            ),
            2 * Math.max(
                Math.abs(this.sceneBBox.min.y - target.y),
                Math.abs(this.sceneBBox.max.y - target.y),
            ),
            2 * Math.max(
                Math.abs(this.sceneBBox.min.z - target.z),
                Math.abs(this.sceneBBox.max.z - target.z),
            ),
        );
        const canvas = renderer.domElement;
        const canvasWToHRatio = canvas.clientWidth / canvas.clientHeight;
        let projectionWidth: number;
        let projectionHeight: number;

        if (viewType === ViewType.TOP) {
            projectionWidth = targetRelativeSceneSize.x;
            projectionHeight = targetRelativeSceneSize.y;
        } else if (viewType === ViewType.SIDE) {
            projectionWidth = targetRelativeSceneSize.x;
            projectionHeight = targetRelativeSceneSize.z;
        } else {
            projectionWidth = targetRelativeSceneSize.y;
            projectionHeight = targetRelativeSceneSize.z;
        }

        const marginRatio = 1.3;
        const visibleProjectionHeight = Math.min(
            consts.MAX_DISTANCE,
            Math.max(projectionHeight, projectionWidth / canvasWToHRatio) * marginRatio,
        );

        if (visibleProjectionHeight < Number.EPSILON) {
            return consts.SIDE_VIEWS_MAX_ZOOM;
        }

        return THREE.MathUtils.clamp(
            consts.ORTHO_FRUSTUM_HEIGHT / visibleProjectionHeight,
            consts.SIDE_VIEWS_MIN_ZOOM,
            consts.SIDE_VIEWS_MAX_ZOOM,
        );
    }

    private getAllVisibleCuboids(view: ViewType = ViewType.PERSPECTIVE, cuboidIDs?: ReadonlySet<number>): THREE.Mesh[] {
        return Object.values(this.drawnObjects)
            .filter(({ cuboid, data }) => cuboid[view].visible && (!cuboidIDs || cuboidIDs.has(data.clientID)))
            .map(({ cuboid }) => cuboid[view]);
    }

    private updateCameraFrustumPlane(viewType?: ViewType): void {
        const setCameraFrustumPlane = (
            camera: THREE.OrthographicCamera,
            center: THREE.Vector3, dimensions: THREE.Vector3,
            view: ViewType,
        ): void => {
            const [width, length] = dimensions.toArray();
            const [cx, cy, cz] = center.toArray();
            const distanceUpToCamera = Math.sqrt(
                (camera.position.x - cx) ** 2 +
                (camera.position.y - cy) ** 2 +
                (camera.position.z - cz) ** 2,
            );

            const MARGIN = 0.1;
            if (view === ViewType.FRONT) {
                const objectOffset = Math.min(1 - ((width / 2) / distanceUpToCamera));
                camera.near = distanceUpToCamera * objectOffset - MARGIN;
                camera.far = camera.near + width + MARGIN * 2;
            } else if (view === ViewType.SIDE) {
                const objectOffset = Math.min(1, 1 - ((length / 2) / distanceUpToCamera));
                camera.near = distanceUpToCamera * objectOffset - MARGIN;
                camera.far = camera.near + length + MARGIN * 2;
            } else if (view === ViewType.TOP) {
                camera.near = 0;
                camera.far = 1000;
            }
        };

        const { selectedCuboid } = this;
        const sceneCenter = this.sceneBBox.getCenter(new THREE.Vector3());
        const sceneDimensions = this.sceneBBox.max.clone().sub(this.sceneBBox.min);

        let center = sceneCenter;
        let dimensions = sceneDimensions;

        if (selectedCuboid) {
            center = selectedCuboid.perspective.position.clone();
            dimensions = selectedCuboid.perspective.scale.clone();
        }

        if (viewType !== ViewType.FRONT) {
            setCameraFrustumPlane(
                this.views.front.camera as THREE.OrthographicCamera, center, dimensions, ViewType.FRONT,
            );
        }

        if (viewType !== ViewType.TOP) {
            setCameraFrustumPlane(
                this.views.top.camera as THREE.OrthographicCamera, center, dimensions, ViewType.TOP,
            );
        }

        if (viewType !== ViewType.SIDE) {
            setCameraFrustumPlane(
                this.views.side.camera as THREE.OrthographicCamera, center, dimensions, ViewType.SIDE,
            );
        }
    }

    private updateSideViewsZoom(): void {
        if (this.activatedElementID !== null && this.activeIssueCuboidID === null && !this.highlightedIDs.size) {
            const { selectedCuboid } = this;
            const { top, front, side } = this.views;

            let memoizedZoom = this.sideViewsZoomMemory[this.activatedElementID];
            const drawnState = this.drawnObjects[this.activatedElementID];
            if (memoizedZoom &&
                drawnState &&
                memoizedZoom.serverID !== null &&
                memoizedZoom.serverID !== drawnState.data.serverID
            ) {
                // oops, it seems that objects were reloaded, reset zoom memory
                this.sideViewsZoomMemory = {};
                memoizedZoom = undefined;
            }

            // Padding in pixels around the object comes from cvat-ui
            const padding = this.model.data.configuration.focusedObjectPadding;
            const baseline = consts.ORTHO_FRUSTUM_HEIGHT;

            // Helper function to compute zoom that fits width/height with corresponding padding
            const computeZoomWithMargin = (
                objWidthWorld: number,
                objHeightWorld: number,
                canvasWidthPx: number,
                canvasHeightPx: number,
                aspect: number,
            ): number => {
                // fallback if padding is too high for the current canvas size
                const marginPx = Math.max(0, Math.min(padding, Math.min(canvasWidthPx, canvasHeightPx) / 4));

                const heightFactor = (canvasHeightPx - 2 * marginPx) / canvasHeightPx;
                const widthFactor = (canvasWidthPx - 2 * marginPx) / canvasWidthPx;
                const zoomFromHeight = (baseline * heightFactor) / Math.max(objHeightWorld, Number.EPSILON);
                const zoomFromWidth = (aspect * baseline * widthFactor) / Math.max(objWidthWorld, Number.EPSILON);

                return Math.min(zoomFromHeight, zoomFromWidth);
            };

            const defaultOrMemoized = (
                computed: number,
                memoized: number | null,
            ): number => (memoized !== null ? memoized : Math.max(
                consts.SIDE_VIEWS_MIN_ZOOM,
                Math.min(computed, consts.SIDE_VIEWS_MAX_ZOOM),
            ));

            const { renderer: { domElement: canvasTop }, camera: cameraTop } = top;
            const { renderer: { domElement: canvasFront }, camera: cameraFront } = front;
            const { renderer: { domElement: canvasSide }, camera: cameraSide } = side;

            // TOP view: X (width), Y (height)
            // considering bbox geometry always equal 1, we only need its scale
            const zoomTopDefault = computeZoomWithMargin(
                selectedCuboid.top.scale.x,
                selectedCuboid.top.scale.y,
                canvasTop.offsetWidth,
                canvasTop.offsetHeight,
                canvasTop.offsetWidth / Math.max(canvasTop.offsetHeight, 1),
            );

            cameraTop.zoom = defaultOrMemoized(zoomTopDefault, memoizedZoom?.top ?? null);
            cameraTop.updateProjectionMatrix();
            cameraTop.updateMatrix();
            this.updateHelperPointsSize(ViewType.TOP);

            // FRONT view: Y (width), Z (height)
            const zoomFrontDefault = computeZoomWithMargin(
                selectedCuboid.front.scale.y,
                selectedCuboid.front.scale.z,
                canvasFront.offsetWidth,
                canvasFront.offsetHeight,
                canvasFront.offsetWidth / Math.max(canvasFront.offsetHeight, 1),
            );
            cameraFront.zoom = defaultOrMemoized(zoomFrontDefault, memoizedZoom?.front ?? null);
            cameraFront.updateProjectionMatrix();
            cameraFront.updateMatrix();
            this.updateHelperPointsSize(ViewType.FRONT);

            // SIDE view: X (width), Z (height)
            const zoomSideDefault = computeZoomWithMargin(
                selectedCuboid.side.scale.x,
                selectedCuboid.side.scale.z,
                canvasSide.offsetWidth,
                canvasSide.offsetHeight,
                canvasSide.offsetWidth / Math.max(canvasSide.offsetHeight, 1),
            );
            cameraSide.zoom = defaultOrMemoized(zoomSideDefault, memoizedZoom?.side ?? null);
            cameraSide.updateProjectionMatrix();
            cameraSide.updateMatrix();
            this.updateHelperPointsSize(ViewType.SIDE);
        }
    }

    private enablePerspectiveDragging(): void {
        const { controls } = this.views.perspective;
        controls.mouseButtons.left = CameraControls.ACTION.ROTATE;
        controls.mouseButtons.right = CameraControls.ACTION.TRUCK;
        controls.touches.one = CameraControls.ACTION.TOUCH_ROTATE;
        controls.touches.two = CameraControls.ACTION.TOUCH_DOLLY_TRUCK;
        controls.touches.three = CameraControls.ACTION.TOUCH_TRUCK;
    }

    private disablePerspectiveDragging(): void {
        const { controls } = this.views.perspective;
        controls.mouseButtons.left = CameraControls.ACTION.NONE;
        controls.mouseButtons.right = CameraControls.ACTION.NONE;
        controls.touches.one = CameraControls.ACTION.NONE;
        controls.touches.two = CameraControls.ACTION.NONE;
        controls.touches.three = CameraControls.ACTION.NONE;
    }

    private onPerspectiveDrag = (): void => {
        if (![Mode.DRAG_CANVAS, Mode.IDLE, Mode.SELECT_REGION].includes(this.mode)) return;
        this.isPerspectiveBeingDragged = true;
        this.enablePerspectiveDragging();
    };

    private onError = (exception: unknown, domain?: string): void => {
        this.dispatchEvent(
            new CustomEvent('canvas.error', {
                bubbles: false,
                cancelable: true,
                detail: {
                    domain,
                    exception: exception instanceof Error ?
                        exception : new Error(`Unknown exception: "${exception}"`),
                },
            }),
        );
    };

    private startAction(view: ViewType, event: MouseEvent): void {
        const clientID = this.activatedElementID;
        if (!this.model.data.configuration.cuboidEditingEnabled || event.detail !== 1 ||
            this.mode !== Mode.IDLE || clientID === null) {
            return;
        }

        const canvas = this.views[view].renderer.domElement;
        const rect = canvas.getBoundingClientRect();
        const { mouseVector } = this.views[view].rayCaster;
        const diffX = event.clientX - rect.left;
        const diffY = event.clientY - rect.top;
        mouseVector.x = (diffX / canvas.clientWidth) * 2 - 1;
        mouseVector.y = -(diffY / canvas.clientHeight) * 2 + 1;
        this.action.rotation.screenInit = { x: diffX, y: diffY };
        this.action.rotation.screenMove = { x: diffX, y: diffY };
        const { data } = this.drawnObjects[clientID];

        if (!data.lock) {
            this.action.scan = view;
            this.model.mode = Mode.EDIT;
        }
    }

    private moveAction(view: ViewType, event: MouseEvent): void {
        event.preventDefault();
        const { clientID } = this.model.data.activeElement;
        if (clientID === null) return;

        const canvas = this.views[view].renderer.domElement;
        const rect = canvas.getBoundingClientRect();
        const { mouseVector } = this.views[view].rayCaster;
        const diffX = event.clientX - rect.left;
        const diffY = event.clientY - rect.top;
        mouseVector.x = (diffX / canvas.clientWidth) * 2 - 1;
        mouseVector.y = -(diffY / canvas.clientHeight) * 2 + 1;
        this.action.rotation.screenMove = { x: diffX, y: diffY };
        if (this.model.mode === Mode.IDLE) this.updateEditCursor(view);
    }

    private clearEditCursor(view: ViewType): void {
        this.views[view].renderer.domElement.classList.remove(...RESIZE_CURSOR_CLASSES, MOVE_CURSOR_CLASS);
    }

    private updateEditCursor(view: ViewType): void {
        this.clearEditCursor(view);
        const { cuboidEditingEnabled } = this.model.data.configuration;
        const { clientID } = this.model.data.activeElement;
        const { cuboid, data } = this.drawnObjects[+clientID] || {};
        if (!cuboidEditingEnabled || this.activeIssueCuboidID !== null || !cuboid || !data || data.lock) return;

        const { camera, rayCaster, renderer } = this.views[view];
        rayCaster.renderer.setFromCamera(rayCaster.mouseVector, camera);
        const direction = cuboid.resizeDirection(view, rayCaster.renderer);
        if (direction) {
            const angle = Math.atan2(direction.y, direction.x);
            const cursor = ((Math.round(angle / (Math.PI / 4)) % 4) + 4) % 4;
            renderer.domElement.classList.add(RESIZE_CURSOR_CLASSES[cursor]);
            return;
        }

        const rotationHelpers = cuboid[view].parent.children.filter((child: THREE.Object3D) => (
            child.name.startsWith(consts.ROTATION_HELPER_NAME)
        ));
        if (!data.pinned && !rayCaster.renderer.intersectObjects(rotationHelpers, false).length &&
            rayCaster.renderer.intersectObject(cuboid[view], false).length) {
            renderer.domElement.classList.add(MOVE_CURSOR_CLASS);
        }
    }

    private translateReferencePlane(coordinates: any): void {
        const topPlane = this.views.top.scene.getObjectByName(Planes.TOP);
        if (topPlane) {
            topPlane.position.x = coordinates.x;
            topPlane.position.y = coordinates.y;
            topPlane.position.z = coordinates.z;
        }
        const sidePlane = this.views.side.scene.getObjectByName(Planes.SIDE);
        if (sidePlane) {
            sidePlane.position.x = coordinates.x;
            sidePlane.position.y = coordinates.y;
            sidePlane.position.z = coordinates.z;
        }
        const frontPlane = this.views.front.scene.getObjectByName(Planes.FRONT);
        if (frontPlane) {
            frontPlane.position.x = coordinates.x;
            frontPlane.position.y = coordinates.y;
            frontPlane.position.z = coordinates.z;
        }
    }

    private resetActions(): void {
        this.action = {
            ...this.action,
            scan: null,
            detected: false,
            translation: null,
            rotation: {
                status: false,
                helper: null,
                recentMouseVector: new THREE.Vector2(0, 0),
            },
            resize: null,
        };
        this.model.mode = Mode.IDLE;
    }

    public transformCuboid(clientID: number, transform: CuboidTransform): void {
        if (!this.model.data.configuration.cuboidEditingEnabled || this.mode !== Mode.IDLE ||
            this.model.data.isFrameUpdating) return;

        const state = this.model.objects.find((object: ObjectState) => object.clientID === clientID);
        const cloud = this.views.perspective.scene.children.find((child) => child instanceof THREE.Points) as
            THREE.Points | undefined;
        if (!state || state.lock || state.outside || !this.drawnObjects[clientID] || !cloud) return;

        const points = transform([...state.points], cloud);
        if (!points) return;

        this.dispatchEvent(new CustomEvent('canvas.edited', { detail: { state, points } }));
    }

    private leaveEditView(view: ViewType): void {
        this.completeActions();
        this.clearEditCursor(view);
    }

    private completeActions(): void {
        if (!this.model.data.configuration.cuboidEditingEnabled ||
            this.mode === Mode.SELECT_REGION || this.activatedElementID === null) return;
        const { scan, detected } = this.action;
        if (!detected) {
            this.resetActions();
            return;
        }

        const { position, rotation, scale } = this.selectedCuboid[scan];
        const points = cuboidToPoints(position, rotation, scale);
        const [state] = this.model.objects.filter(
            (_state: any): boolean => _state.clientID === Number(this.selectedCuboid[scan].name),
        );
        this.dispatchEvent(
            new CustomEvent('canvas.edited', {
                bubbles: false,
                cancelable: true,
                detail: {
                    state,
                    points,
                },
            }),
        );

        this.translateReferencePlane(position.clone());
        this.resetActions();
    }

    private onGroupDone(objects?: any[], duration?: number): void {
        if (objects && objects.length !== 0) {
            this.dispatchEvent(
                new CustomEvent('canvas.grouped', {
                    bubbles: false,
                    cancelable: true,
                    detail: {
                        duration,
                        states: objects,
                    },
                }),
            );
        } else {
            this.dispatchEvent(
                new CustomEvent('canvas.canceled', {
                    bubbles: false,
                    cancelable: true,
                }),
            );
        }

        this.mode = Mode.IDLE;
    }

    private onMergeDone(objects: any[] | null, duration?: number): void {
        if (objects) {
            const event: CustomEvent = new CustomEvent('canvas.merged', {
                bubbles: false,
                cancelable: true,
                detail: {
                    duration,
                    states: objects,
                },
            });

            this.dispatchEvent(event);
        } else {
            const event: CustomEvent = new CustomEvent('canvas.canceled', {
                bubbles: false,
                cancelable: true,
            });

            this.dispatchEvent(event);
        }

        this.mode = Mode.IDLE;
    }

    private onSplitDone(object: ObjectState, duration?: number): void {
        if (object) {
            const event: CustomEvent = new CustomEvent('canvas.splitted', {
                bubbles: false,
                cancelable: true,
                detail: {
                    duration,
                    state: object,
                    frame: object.frame,
                },
            });

            this.dispatchEvent(event);
        } else {
            const event: CustomEvent = new CustomEvent('canvas.canceled', {
                bubbles: false,
                cancelable: true,
            });

            this.dispatchEvent(event);
        }

        this.controller.split({ enabled: false });
        this.mode = Mode.IDLE;
    }

    private receiveShapeColor(state: ObjectState | DrawnObjectData): string {
        const includedInto = (states: ObjectState[]): boolean => states
            .some((_state: ObjectState): boolean => _state.clientID === state.clientID);
        const { colorBy } = this.model.data.configuration;

        if (this.mode === Mode.GROUP && includedInto(this.statesToBeGrouped)) {
            return consts.GROUPING_COLOR;
        }

        if (this.mode === Mode.MERGE && includedInto(this.statesToBeMerged)) {
            return consts.MERGING_COLOR;
        }

        if (this.mode === Mode.SPLIT && this.stateToBeSplitted?.clientID === state.clientID) {
            return consts.SPLITTING_COLOR;
        }

        if (state instanceof ObjectState) {
            if (colorBy === 'Label') {
                return state.label.color;
            }

            if (colorBy === 'Group') {
                return state.group?.color || consts.DEFAULT_GROUP_COLOR;
            }

            return state.color;
        }

        if (colorBy === 'Label') {
            return state.labelColor;
        }

        if (colorBy === 'Group') {
            return state.groupColor;
        }

        return state.color;
    }

    private updateCuboidAppearance(cuboid: CuboidModel, data: DrawnObjectData | ObjectState): void {
        const {
            outlinedBorders, selectedShapeOpacity, shapeOpacity, orientationVisibility,
        } =
            this.model.data.configuration;
        const highlighted = this.highlightedIDs.has(data.clientID);
        const active = highlighted || data.clientID === this.activatedElementID;
        let color = this.receiveShapeColor(data);
        if (this.highlightedIDs.size && this.highlightColor) {
            color = highlighted ? this.highlightColor : consts.SHADED_COLOR;
        }
        cuboid.setColor(color);
        cuboid.setOpacity(active ? selectedShapeOpacity : shapeOpacity);
        if (outlinedBorders && !this.highlightedIDs.size && !cuboid.isGroundTruth) {
            cuboid.setOutlineColor(outlinedBorders);
        }
        cuboid.setOrientationVisibility(orientationVisibility);
    }

    private addCuboid(state: ObjectState): CuboidModel {
        const { outlinedBorders } = this.model.data.configuration;
        const outline = state.occluded ? 'dashed' : 'line';
        const cuboid = new CuboidModel(outline, outlinedBorders || '#ffffff', state.isGroundTruth);
        cuboid.setName(String(state.clientID));
        this.updateCuboidAppearance(cuboid, state);
        cuboid.setPosition(state.points[0], state.points[1], state.points[2]);
        cuboid.setScale(state.points[6], state.points[7], state.points[8]);
        cuboid.setRotation(state.points[3], state.points[4], state.points[5]);

        cuboid[ViewType.PERSPECTIVE].visible = !(state.hidden || state.outside);
        for (const view of BOTTOM_VIEWS) {
            cuboid[view].visible = false;
        }

        return cuboid;
    }

    private updateOrthographicCuboidVisibility(cuboid: CuboidModel, activated: boolean): void {
        const highlighted = this.highlightedIDs.has(Number(cuboid.perspective.name));
        const visible = cuboid.perspective.visible && (this.highlightedIDs.size ?
            highlighted : activated || this.activeIssueCuboidID !== null);
        for (const view of BOTTOM_VIEWS) {
            const mesh = cuboid[view];
            if (cuboid.isGroundTruth) {
                mesh.visible = visible;
                continue;
            }

            if (mesh.visible !== visible) {
                mesh.visible = visible;
                if (visible) {
                    createCuboidEdges(mesh);
                } else {
                    removeCuboidEdges(mesh);
                }
            }
            if (visible) {
                const edge = mesh.getObjectByName(consts.CUBOID_EDGE_NAME) as THREE.LineSegments;
                const line = edge.material as THREE.LineBasicMaterial;
                if (highlighted) {
                    line.color.copy(cuboid.wireframe.material.color);
                } else {
                    line.color.set('#ffffff');
                }
            }
        }
    }

    private deactivateObject(): void {
        const { shapeOpacity } = this.model.data.configuration;
        if (this.activatedElementID !== null) {
            const { cuboid } = this.drawnObjects[this.activatedElementID];
            cuboid.setOpacity(shapeOpacity);
            this.updateOrthographicCuboidVisibility(cuboid, false);
            for (const view of BOTTOM_VIEWS) {
                cuboid.setResizeHelpers(view, false);
                this.clearEditCursor(view);
                removeRotationHelper(cuboid[view]);
            }
            this.activatedElementID = null;
        }
    }

    private activateObject(): void {
        const { selectedShapeOpacity, cuboidEditingEnabled } = this.model.data.configuration;
        const { clientID } = this.model.data.activeElement;
        if (clientID !== null && this.drawnObjects[+clientID]?.cuboid?.perspective?.visible) {
            const { cuboid, data } = this.drawnObjects[+clientID];
            cuboid.setOpacity(selectedShapeOpacity);
            this.updateOrthographicCuboidVisibility(cuboid, true);

            if (cuboidEditingEnabled && !data.lock) {
                for (const view of BOTTOM_VIEWS) {
                    cuboid.setResizeHelpers(view, true);
                    createRotationHelper(cuboid, view);
                }
                BOTTOM_VIEWS.forEach((view) => this.updateHelperPointsSize(view));
            }

            this.activatedElementID = +clientID;
            if (this.activeIssueCuboidID === null && !this.highlightedIDs.size) {
                this.rotatePlane(null, null);
                this.focusSelectedCuboid();
                this.updateCameraFrustumPlane();
            }
        }
    }

    private createObjects(states: ObjectState[]): void {
        states.forEach((state: ObjectState) => {
            const cuboid = this.addCuboid(state);
            this.addSceneChildren(cuboid);
            this.updateOrthographicCuboidVisibility(cuboid, false);
            this.drawnObjects[state.clientID] = {
                cuboid,
                data: drawnDataFromState(state),
            };
        });
    }

    private updateObjects(states: ObjectState[]): void {
        states.forEach((state: ObjectState) => {
            const {
                clientID, points, color, label, group, occluded, outside, hidden,
            } = state;
            const { cuboid, data } = this.drawnObjects[clientID];

            if (points.length !== data.points.length ||
                points.some((point: number, idx: number) => point !== data.points[idx])) {
                cuboid.setPosition(state.points[0], state.points[1], state.points[2]);
                cuboid.setScale(state.points[6], state.points[7], state.points[8]);
                cuboid.setRotation(state.points[3], state.points[4], state.points[5]);
            }

            if (
                color !== data.color ||
                label.id !== data.labelID ||
                group.id !== data.groupID ||
                group.color !== data.groupColor
            ) {
                this.updateCuboidAppearance(cuboid, state);
            }

            if (outside !== data.outside || hidden !== data.hidden) {
                cuboid.perspective.visible = !(outside || hidden);
                this.updateOrthographicCuboidVisibility(cuboid, clientID === this.activatedElementID);
            }

            if (!cuboid.isGroundTruth && occluded !== data.occluded) {
                this.deleteObjects([clientID]);
                this.createObjects([state]);
                return;
            }

            this.drawnObjects[clientID].data = drawnDataFromState(state);
        });
    }

    private deleteObjects(clientIDs: number[]): void {
        clientIDs.forEach((clientID: number): void => {
            const { cuboid } = this.drawnObjects[clientID];
            this.removeSceneChildren(cuboid, clientID);
        });
    }

    private setupObjectsIncremental(states: ObjectState[]): void {
        const created = states.filter((state: ObjectState): boolean => !(state.clientID in this.drawnObjects));
        const updated = states.filter((state: ObjectState): boolean => (
            state.clientID in this.drawnObjects && this.drawnObjects[state.clientID].data.updated !== state.updated
        ));
        const deleted = Object.keys(this.drawnObjects).map((key: string): number => +key)
            .filter((clientID: number): boolean => (
                states.findIndex((state: ObjectState) => state.clientID === clientID) === -1
            ));

        this.deactivateObject();
        this.createObjects(created);
        this.updateObjects(updated);
        this.deleteObjects(deleted);
        this.activateObject();
    }

    private addSceneChildren(shapeObject: CuboidModel): void {
        this.views.perspective.scene.children[0].add(shapeObject.perspective);
        this.views.top.scene.children[0].add(shapeObject.top);
        this.views.side.scene.children[0].add(shapeObject.side);
        this.views.front.scene.children[0].add(shapeObject.front);
    }

    private removeSceneChildren(shapeObject: CuboidModel, clientID: number): void {
        this.views.perspective.scene.children[0].remove(shapeObject.perspective);
        this.views.top.scene.children[0].remove(shapeObject.top);
        this.views.side.scene.children[0].remove(shapeObject.side);
        this.views.front.scene.children[0].remove(shapeObject.front);

        shapeObject.dispose();
        delete this.drawnObjects[clientID];
    }

    private dispatchEvent(event: CustomEvent): void {
        this.views.perspective.renderer.domElement.dispatchEvent(event);
    }

    public notify(model: Canvas3dModel & Master, reason: UpdateReasons): void {
        const resetColor = (list: ObjectState[]): void => {
            list.forEach((state: ObjectState) => {
                const { clientID } = state;
                const { cuboid } = this.drawnObjects[clientID] || {};
                if (cuboid) {
                    cuboid.setColor(this.receiveShapeColor(state));
                }
            });
        };

        if (reason === UpdateReasons.IMAGE_CHANGED) {
            const frameNumber = model.data.imageID;
            const { domElement } = this.views.perspective.renderer;
            domElement.removeAttribute('data-frame-number');
            this.statesToBeGrouped = [];
            this.clearScene();

            const onPCDLoadSuccess = (points: PointCloudPoints): void => {
                try {
                    this.onSceneImageLoaded(points);
                    this.updateCameraRayHelpers(model.data.cameraRays);
                    model.updateCanvasObjects();
                    domElement.setAttribute('data-frame-number', String(frameNumber));
                } finally {
                    model.unlockFrameUpdating();
                    this.dispatchEvent(new CustomEvent('canvas.setup'));
                }
            };

            try {
                if (model.data.image) {
                    const loader = new PCDLoader();
                    this.views.perspective.renderer.dispose();
                    if (this.controller.imageIsDeleted) {
                        try {
                            this.render();
                            const [container] = window.document.getElementsByClassName('cvat-canvas-container');
                            const overlay = window.document.createElement('canvas');
                            overlay.classList.add('cvat_3d_canvas_deleted_overlay');
                            overlay.style.width = '100%';
                            overlay.style.height = '100%';
                            overlay.style.position = 'absolute';
                            overlay.style.top = '0px';
                            overlay.style.left = '0px';
                            container.appendChild(overlay);
                            const { clientWidth: width, clientHeight: height } = overlay;
                            overlay.width = width;
                            overlay.height = height;
                            const canvasContext = overlay.getContext('2d');
                            const fontSize = width / 10;
                            canvasContext.font = `bold ${fontSize}px serif`;
                            canvasContext.textAlign = 'center';
                            canvasContext.lineWidth = fontSize / 20;
                            canvasContext.strokeStyle = 'white';
                            canvasContext.strokeText('IMAGE REMOVED', width / 2, height / 2);
                            canvasContext.fillStyle = 'black';
                            canvasContext.fillText('IMAGE REMOVED', width / 2, height / 2);
                            domElement.setAttribute('data-frame-number', String(frameNumber));
                            this.dispatchEvent(new CustomEvent('canvas.setup'));
                        } finally {
                            model.unlockFrameUpdating();
                        }
                    } else {
                        const { imageData } = model.data.image;
                        imageData.process({
                            serialize: serializeGeometry,
                            deserialize: deserializeGeometry,
                            run: async (blob: Blob): Promise<PointCloudPoints> => {
                                const data = await blob.arrayBuffer();
                                const defaultImpl = console.error;
                                // loader.parse will throw some errors to console when nan values are in PCD file
                                // there is not way to prevent it, because three.js opinion is that nan values
                                // in input data is incorrect
                                let cloud = null;
                                try {
                                    console.error = () => { };
                                    cloud = loader.parse(data);
                                } finally {
                                    console.error = defaultImpl;
                                }

                                const {
                                    position, color, normal, intensity, label,
                                } = cloud.geometry.attributes;
                                cloud.material.vertexColors = true;
                                const positions = position.array as Float32Array;
                                const colors = color ? color.array as Float32Array : new Float32Array(positions.length);
                                const normals = normal?.array as Float32Array | undefined;
                                const intensities = intensity?.array as Float32Array | undefined;
                                const labels = label ? new Float32Array(label.array.length) : undefined;
                                // keeps track of the next valid point index to write
                                let validPointCount = 0;

                                // process points inline for performance reasons,
                                // since the number of points can be very large
                                for (let i = 0; i < positions.length; i += 3) {
                                    const x = positions[i];
                                    const y = positions[i + 1];
                                    const z = positions[i + 2];
                                    if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) {
                                        continue;
                                    }

                                    const target = validPointCount * 3;
                                    if (target !== i) {
                                        positions[target] = x;
                                        positions[target + 1] = y;
                                        positions[target + 2] = z;
                                    }

                                    if (color && Number.isFinite(colors[i]) && Number.isFinite(colors[i + 1]) &&
                                        Number.isFinite(colors[i + 2])) {
                                        if (target !== i) {
                                            colors[target] = colors[i];
                                            colors[target + 1] = colors[i + 1];
                                            colors[target + 2] = colors[i + 2];
                                        }
                                    } else {
                                        colors[target] = 255;
                                        colors[target + 1] = 255;
                                        colors[target + 2] = 255;
                                    }

                                    if (normals) {
                                        if (Number.isFinite(normals[i]) && Number.isFinite(normals[i + 1]) &&
                                            Number.isFinite(normals[i + 2])) {
                                            if (target !== i) {
                                                normals[target] = normals[i];
                                                normals[target + 1] = normals[i + 1];
                                                normals[target + 2] = normals[i + 2];
                                            }
                                        } else {
                                            normals[target] = 0;
                                            normals[target + 1] = 0;
                                            normals[target + 2] = 0;
                                        }
                                    }

                                    if (intensities && validPointCount !== i / 3) {
                                        intensities[validPointCount] = intensities[i / 3];
                                    }
                                    if (labels) {
                                        labels[validPointCount] = label.array[i / 3];
                                    }
                                    validPointCount++;
                                }

                                if (validPointCount) {
                                    if (validPointCount * 3 !== positions.length) {
                                        cloud.geometry.setAttribute('position',
                                            new THREE.BufferAttribute(positions.subarray(0, validPointCount * 3), 3));
                                    }
                                    if (!color || validPointCount * 3 !== colors.length) {
                                        cloud.geometry.setAttribute('color',
                                            new THREE.BufferAttribute(colors.subarray(0, validPointCount * 3), 3));
                                    }
                                    if (normals && validPointCount * 3 !== normals.length) {
                                        cloud.geometry.setAttribute('normal',
                                            new THREE.BufferAttribute(normals.subarray(0, validPointCount * 3), 3));
                                    }
                                    if (intensities && validPointCount !== intensities.length) {
                                        cloud.geometry.setAttribute('intensity',
                                            new THREE.BufferAttribute(intensities.subarray(0, validPointCount), 1));
                                    }
                                    if (labels) {
                                        cloud.geometry.setAttribute('label',
                                            new THREE.BufferAttribute(labels.subarray(0, validPointCount), 1));
                                    }
                                }

                                cloud.geometry.computeBoundingSphere();
                                cloud.geometry.computeBoundingBox();
                                return cloud;
                            },
                        }).then(onPCDLoadSuccess);
                        const [overlay] = window.document.getElementsByClassName('cvat_3d_canvas_deleted_overlay');
                        if (overlay) {
                            overlay.remove();
                        }
                    }
                }
            } catch (error: any) {
                model.unlockFrameUpdating();
                throw error;
            }
        } else if (reason === UpdateReasons.CONFIG_UPDATED) {
            const config = { ...model.data.configuration };
            this.updateRoi();
            for (const key of Object.keys(this.drawnObjects)) {
                const clientID = +key;
                const { cuboid, data } = this.drawnObjects[clientID];
                this.updateCuboidAppearance(cuboid, data);
            }

            const perspectivePointSize = PERSPECTIVE_POINT_CLOUD_SIZE * config.pointCloudSizeScale;
            const orthographicPointSize = ORTHOGRAPHIC_POINT_CLOUD_SIZE * config.pointCloudSizeScale;
            ALL_VIEWS.forEach((view) => {
                const cloud = this.views[view].scene.children.find((child) => child instanceof THREE.Points);
                if (cloud instanceof THREE.Points) {
                    (cloud.material as THREE.PointsMaterial).size = view === ViewType.PERSPECTIVE ?
                        perspectivePointSize : orthographicPointSize;
                }
            });

            BOTTOM_VIEWS.forEach((view) => {
                // in case of changing control points size, need to update all helper points size
                this.updateHelperPointsSize(view);
            });
        } else if (reason === UpdateReasons.CAMERA_RAY_CHANGED) {
            this.updateCameraRayHelpers(model.data.cameraRays);
        } else if (reason === UpdateReasons.SHAPE_ACTIVATED) {
            this.deactivateObject();
            this.activateObject();
            this.updateSideViewsZoom();
        } else if (reason === UpdateReasons.DRAW) {
            const data: DrawData = this.controller.drawData;
            if (Number.isInteger(data.redraw)) {
                if (this.drawnObjects[data.redraw]?.cuboid?.perspective?.visible) {
                    const { cuboid } = this.drawnObjects[data.redraw];
                    this.cube.perspective = cuboid.perspective.clone() as THREE.Mesh;
                    cuboid.perspective.visible = false;
                } else {
                    // an object must be drawn and visible to be redrawn
                    model.cancel();
                    return;
                }
            } else if (data.initialState) {
                if (!data.initialState.outside && !data.initialState.hidden) {
                    this.cube = this.addCuboid(data.initialState);
                } else {
                    // an object must visible to paste it
                    model.cancel();
                    return;
                }
            } else {
                this.cube = new CuboidModel('line', '#ffffff');
                this.cube.setOrientationVisibility(this.model.data.configuration.orientationVisibility);
            }

            this.cube.setName('drawTemplate');
            if (data.issueRegion) {
                applyIssueCuboidStyle(this.cube);
            }
            this.deactivateObject();
            this.views[ViewType.PERSPECTIVE].scene.children[0].add(this.cube.perspective);
        } else if (reason === UpdateReasons.OBJECTS_UPDATED) {
            this.setupObjectsIncremental(model.objects);
        } else if (reason === UpdateReasons.DRAG_CANVAS) {
            this.isPerspectiveBeingDragged = true;
            this.dispatchEvent(
                new CustomEvent('canvas.dragstart', {
                    bubbles: false,
                    cancelable: true,
                }),
            );
            model.data.activeElement.clientID = null;
            this.deactivateObject();
        } else if (reason === UpdateReasons.CANCEL) {
            if (this.mode === Mode.DRAG_CANVAS) {
                this.isPerspectiveBeingDragged = false;
                this.dispatchEvent(
                    new CustomEvent('canvas.dragstop', {
                        bubbles: false,
                        cancelable: true,
                    }),
                );
            }

            if (this.mode === Mode.DRAW) {
                this.controller.drawData.enabled = false;
                const { redraw } = this.controller.drawData;
                if (Number.isInteger(redraw)) {
                    this.drawnObjects[redraw].cuboid.perspective.visible = true;
                    this.controller.drawData.redraw = undefined;
                }
                const scene = this.views[ViewType.PERSPECTIVE].scene.children[0];
                const template = scene.getObjectByName('drawTemplate');
                if (template) {
                    scene.remove(template);
                }
                if (this.controller.drawData.issueRegion) this.cube.dispose();
            }

            if (this.mode === Mode.MERGE) {
                const { statesToBeMerged } = this;
                this.statesToBeMerged = [];
                resetColor(statesToBeMerged);
                this.model.merge({ enabled: false });
            }

            if (this.mode === Mode.GROUP) {
                const { statesToBeGrouped } = this;
                this.statesToBeGrouped = [];
                resetColor(statesToBeGrouped);
                this.model.group({ enabled: false });
            }

            if (this.mode === Mode.SPLIT) {
                if (this.stateToBeSplitted) {
                    const state = this.stateToBeSplitted;
                    this.stateToBeSplitted = null;
                    this.drawnObjects[state.clientID].cuboid.setColor(this.receiveShapeColor(state));
                }
                this.model.split({ enabled: false });
            }

            this.mode = Mode.IDLE;
            this.dispatchEvent(new CustomEvent('canvas.canceled'));
        } else if (reason === UpdateReasons.FITTED_CANVAS) {
            this.fitCanvas(false);
            this.dispatchEvent(new CustomEvent('canvas.fit'));
        } else if (reason === UpdateReasons.GROUP) {
            if (!model.groupData.enabled && this.statesToBeGrouped.length) {
                this.onGroupDone(this.statesToBeGrouped);
                resetColor(this.statesToBeGrouped);
            } else if (model.groupData.enabled) {
                this.deactivateObject();
                this.statesToBeGrouped = [];
                model.data.activeElement.clientID = null;
            }
        } else if (reason === UpdateReasons.SPLIT) {
            this.deactivateObject();
            this.stateToBeSplitted = null;
            model.data.activeElement.clientID = null;
        } else if (reason === UpdateReasons.MERGE) {
            if (!model.mergeData.enabled && this.statesToBeMerged.length) {
                this.onMergeDone(this.statesToBeMerged);
                resetColor(this.statesToBeMerged);
            } else if (model.mergeData.enabled) {
                this.deactivateObject();
                this.statesToBeMerged = [];
                model.data.activeElement.clientID = null;
            }
        } else if (reason === UpdateReasons.DATA_FAILED) {
            this.onError(model.exception, 'data fetching');
        }
    }

    private hasPointCloud(view: ViewType): boolean {
        return this.views[view].scene.children[0] instanceof THREE.Points;
    }

    private clearScene(): void {
        this.highlightedIDs.clear();
        this.highlightColor = null;
        this.issueCuboids?.clear();
        this.issueCuboids = null;
        this.activeIssueCuboidID = null;
        Object.entries(this.drawnObjects).forEach(([clientID, { cuboid }]) => {
            this.removeSceneChildren(cuboid, +clientID);
        });

        this.drawnObjects = {};
        this.activatedElementID = null;
        this.cameraRayHelpers = [];
        this.roiMesh = null;

        Object.keys(this.views).forEach((view: string): void => {
            const viewData = this.views[view as keyof Views];
            disposeScene(viewData.scene);
        });
    }

    private updateRoi(): void {
        if (this.roiMesh) {
            this.views.perspective.scene.remove(this.roiMesh);
            disposeObject3D(this.roiMesh);
            this.roiMesh = null;
        }

        const { roi } = this.model.data.configuration;
        if (!roi?.enabled || !this.hasPointCloud(ViewType.PERSPECTIVE)) return;

        const circumferenceSegments = 128;
        const thicknessInCloudUnits = roi.thickness / 10;
        const tubeRadius = thicknessInCloudUnits / 2;

        const mesh = new THREE.Mesh(
            new THREE.TorusGeometry(roi.radius, tubeRadius, undefined, circumferenceSegments),
            new THREE.MeshBasicMaterial({ color: roi.color, side: THREE.DoubleSide }),
        );
        // ignore ray intersection with ROI
        mesh.raycast = (): void => {};
        this.views.perspective.scene.add(mesh);
        this.roiMesh = mesh;
    }

    private updateCameraRayHelpers(cameraRays: CameraRayData[]): void {
        this.cameraRayHelpers.forEach((cameraRayHelper) => {
            cameraRayHelper.parent?.remove(cameraRayHelper);
            disposeObject3D(cameraRayHelper);
        });
        this.cameraRayHelpers = [];

        const rayLength = Math.max(this.sceneBBox.getSize(new THREE.Vector3()).length(), 20);
        const headLength = 2;
        const headWidth = 1;
        const lineWidth = 2;

        ALL_VIEWS.forEach((view: ViewType): void => {
            cameraRays.forEach(({ ray, color }): void => {
                const cameraRayHelper = new ThickArrowHelper(
                    ray.direction,
                    ray.origin,
                    rayLength,
                    color,
                    headLength,
                    headWidth,
                    lineWidth,
                    this.views[view].renderer.getDrawingBufferSize(new THREE.Vector2()),
                );

                this.views[view].scene.add(cameraRayHelper);
                this.cameraRayHelpers.push(cameraRayHelper);
            });
        });
    }

    private updateRotationHelperPos(): void {
        const cuboid = this.selectedCuboid;
        if (!cuboid) {
            return;
        }

        BOTTOM_VIEWS.forEach((view: ViewType): void => {
            const rotationHelper = cuboid[view].parent.getObjectByName(consts.ROTATION_HELPER_NAME);
            if (rotationHelper) {
                const position = cuboid.getRotationHelperPosition(view, rotationHelper.scale.x);
                rotationHelper.position.copy(position);
            }
        });
    }

    private updateHelperPointsSize(viewType: ViewType): void {
        const helperWorldPointsSize = this.computeHelperSphereWorldSize(viewType);
        if (viewType !== ViewType.PERSPECTIVE) {
            const { scene } = this.views[viewType];
            if (!this.hasPointCloud(viewType)) {
                return;
            }

            // as physical size is 1, we just scale to target size
            const rotationObject = scene.children[0]?.getObjectByName(consts.ROTATION_HELPER_NAME);
            if (rotationObject) {
                rotationObject.scale.set(helperWorldPointsSize, helperWorldPointsSize, helperWorldPointsSize);
                const cuboid = this.selectedCuboid;
                if (cuboid) {
                    rotationObject.position.copy(cuboid.getRotationHelperPosition(viewType, helperWorldPointsSize));
                }
            }

            scene.children[0].children
                .filter((child: THREE.Object3D) => child.name.startsWith(consts.RESIZE_HELPER_NAME))
                .forEach((child: THREE.Object3D) => {
                    child.scale.set(helperWorldPointsSize, helperWorldPointsSize, helperWorldPointsSize);
                });
        }
    }

    /**
     * Compute helper sphere size in world units for orthographic cameras.
     *
     * Goal: given desired helper size in pixels (controlsPointSize) and the current
     * canvas size in pixels, convert that into world-space radius/diameter so that
     * helpers (rotation/resize spheres) appear with consistent on-screen size.
     *
     * This method only targets orthographic views (BOTTOM_VIEWS). For perspective
     *   views, apparent size depends on distance to the camera and FOV.
     */
    private computeHelperSphereWorldSize(viewType: ViewType): number {
        const { controlPointsSize: controlPointSizePx } = this.model.data.configuration;
        const view = this.views[viewType];
        const camera = view.camera as THREE.OrthographicCamera;
        const canvas = view.renderer.domElement;
        if (!camera || !canvas) {
            return controlPointSizePx;
        }

        // 1) Baseline vertical frustum height in world units divided by zoom
        const baselineWorldHeight = consts.ORTHO_FRUSTUM_HEIGHT; // ORTHO_FRUSTUM_HEIGHT
        const visibleWorldHeight = baselineWorldHeight / Math.max(camera.zoom, Number.EPSILON);

        // 2) World units per one pixel along vertical axis
        const canvasHeightPx = canvas.clientHeight || canvas.parentElement?.clientHeight || 1;
        const worldPerPixelY = visibleWorldHeight / canvasHeightPx;

        // 3) Convert desired pixel size to world units
        // 1.5 is a scaling factor for better visibility
        const helperWorldSize = controlPointSizePx * worldPerPixelY * 1.5;

        return helperWorldSize;
    }

    private onSceneImageLoaded(points: PointCloudPoints): void {
        // eslint-disable-next-line no-param-reassign
        points.material.size = PERSPECTIVE_POINT_CLOUD_SIZE * this.model.data.configuration.pointCloudSizeScale;
        points.material.color.set(new THREE.Color(0xffffff));

        const { controls } = this.views.perspective;
        controls.mouseButtons.wheel = CameraControls.ACTION.DOLLY;

        const material = points.material.clone();
        if (!this.views.perspective.camera) return;

        this.sceneBBox = new THREE.Box3().setFromObject(points);
        const origin = new THREE.Vector3(0, 0, 0);
        const target = this.sceneBBox.containsPoint(origin) ? origin : this.sceneBBox.getCenter(new THREE.Vector3());

        const boundingSphere = this.sceneBBox.getBoundingSphere(new THREE.Sphere());
        const perspectiveCamera = this.views.perspective.camera as THREE.PerspectiveCamera;
        const verticalFOV = THREE.MathUtils.degToRad(perspectiveCamera.fov);
        const horizontalFOV = 2 * Math.atan(Math.tan(verticalFOV / 2) * perspectiveCamera.aspect);
        const targetEnclosingRadius = boundingSphere.radius + boundingSphere.center.distanceTo(target);
        // when drawing a sphere with its center in the target and radius equal to the targetEnclosingRadius
        // it must fully enclose the scene
        const cameraToTargetDistance = targetEnclosingRadius /
            Math.sin(Math.min(verticalFOV, horizontalFOV) / 2);
        const marginRatio = 1.3;
        const distance = THREE.MathUtils.clamp(
            cameraToTargetDistance * marginRatio,
            consts.MIN_DISTANCE,
            consts.MAX_DISTANCE,
        );

        // Start 45 degrees above the target in the negative X/negative Y quadrant.
        const horizontalDistance = distance / Math.sqrt(2);
        const distanceAlongAxis = horizontalDistance / Math.sqrt(2);
        this.cameraSettings.perspective.position = [
            target.x - distanceAlongAxis,
            target.y - distanceAlongAxis,
            target.z + horizontalDistance,
        ];
        this.cameraSettings.perspective.lookAt = [target.x, target.y, target.z];
        const perspectiveCloud = points.clone();
        this.views.perspective.scene.add(perspectiveCloud);

        const axesHelper = new THREE.AxesHelper(5);
        axesHelper.position.copy(target);
        this.views.perspective.scene.add(axesHelper);
        // Setup TopView
        const canvasTopView = this.views.top.renderer.domElement;
        const topScenePlane = new THREE.Mesh(
            new THREE.PlaneGeometry(
                canvasTopView.offsetHeight,
                canvasTopView.offsetWidth,
                canvasTopView.offsetHeight,
                canvasTopView.offsetWidth,
            ),
            new THREE.MeshBasicMaterial({
                color: 0xffffff,
                visible: false,
            }),
        );
        topScenePlane.position.set(0, 0, 0);
        topScenePlane.name = Planes.TOP;
        (topScenePlane.material as THREE.MeshBasicMaterial).side = THREE.DoubleSide;
        (topScenePlane as any).verticesNeedUpdate = true;
        // eslint-disable-next-line no-param-reassign
        points.material = material;
        material.size = ORTHOGRAPHIC_POINT_CLOUD_SIZE * this.model.data.configuration.pointCloudSizeScale;
        const topCloud = points.clone();
        this.views.top.scene.add(topCloud);
        this.views.top.scene.add(topScenePlane);
        // Setup Side View
        const canvasSideView = this.views.side.renderer.domElement;
        const sideScenePlane = new THREE.Mesh(
            new THREE.PlaneGeometry(
                canvasSideView.offsetHeight,
                canvasSideView.offsetWidth,
                canvasSideView.offsetHeight,
                canvasSideView.offsetWidth,
            ),
            new THREE.MeshBasicMaterial({
                color: 0x00ff00,
                visible: false,
                opacity: 0.5,
            }),
        );
        sideScenePlane.position.set(0, 0, 0);
        sideScenePlane.rotation.set(0, 0, 0);
        sideScenePlane.name = Planes.SIDE;
        (sideScenePlane.material as THREE.MeshBasicMaterial).side = THREE.DoubleSide;
        (sideScenePlane as any).verticesNeedUpdate = true;
        const sideCloud = points.clone();
        this.views.side.scene.add(sideCloud);
        this.views.side.scene.add(sideScenePlane);
        // Setup front View
        const canvasFrontView = this.views.front.renderer.domElement;
        const frontScenePlane = new THREE.Mesh(
            new THREE.PlaneGeometry(
                canvasFrontView.offsetHeight,
                canvasFrontView.offsetWidth,
                canvasFrontView.offsetHeight,
                canvasFrontView.offsetWidth,
            ),
            new THREE.MeshBasicMaterial({
                color: 0xffffff,
                visible: false,
            }),
        );
        frontScenePlane.position.set(0, 0, 0);
        frontScenePlane.rotation.set(0, 0, 0);
        frontScenePlane.name = Planes.FRONT;
        (frontScenePlane.material as THREE.MeshBasicMaterial).side = THREE.DoubleSide;
        (frontScenePlane as any).verticesNeedUpdate = true;
        const frontCloud = points.clone();
        this.views.front.scene.add(frontCloud);
        this.views.front.scene.add(frontScenePlane);

        this.updateRoi();

        if (this.mode === Mode.DRAW) {
            this.views[ViewType.PERSPECTIVE].scene.children[0].add(this.cube.perspective);
        }
    }

    private positionAllViews(x: number, y: number, z: number, animation: boolean): void {
        if (
            this.views.perspective.controls &&
            this.views.top.controls &&
            this.views.side.controls &&
            this.views.front.controls
        ) {
            this.views.perspective.controls.setLookAt(
                this.cameraSettings.perspective.position[0],
                this.cameraSettings.perspective.position[1],
                this.cameraSettings.perspective.position[2],
                x, y, z, animation,
            );

            const target = new THREE.Vector3(x, y, z);
            for (const cameraType of BOTTOM_VIEWS) {
                const { camera } = this.views[cameraType];
                camera.position.set(
                    x + this.cameraSettings[cameraType].position[0],
                    y + this.cameraSettings[cameraType].position[1],
                    z + this.cameraSettings[cameraType].position[2],
                );
                camera.lookAt(x, y, z);
                camera.zoom = this.getDefaultSideViewZoom(cameraType, target);
                camera.updateProjectionMatrix();
            }
        }
    }

    private resizeRendererToDisplaySize(viewType: ViewType, view: RenderView): void {
        const { camera, renderer } = view;
        const canvas = renderer.domElement;
        if (!canvas.parentElement) {
            return;
        }
        const width = canvas.parentElement.clientWidth;
        const height = canvas.parentElement.clientHeight;
        const shouldResize = canvas.clientWidth !== width || canvas.clientHeight !== height;
        if (shouldResize && camera && view.camera) {
            if (camera instanceof THREE.PerspectiveCamera) {
                camera.aspect = width / height;
            } else {
                const viewSize = consts.ORTHO_FRUSTUM_HEIGHT;
                const aspectRatio = width / height;
                camera.left = (-aspectRatio * viewSize) / 2;
                camera.right = (aspectRatio * viewSize) / 2;
                camera.top = viewSize / 2;
                camera.bottom = -viewSize / 2;
            }

            view.renderer.setSize(width, height);
            if (camera instanceof THREE.OrthographicCamera) {
                this.updateHelperPointsSize(viewType);
            }
            this.cameraRayHelpers.forEach((cameraRayHelper) => {
                if (cameraRayHelper.parent === view.scene) {
                    cameraRayHelper.setResolution(renderer.getDrawingBufferSize(new THREE.Vector2()));
                }
            });
            view.camera.updateProjectionMatrix();
        }
    }

    private renderRayCaster = (viewType: RenderView): void => {
        if ((this.activeIssueCuboidID !== null || this.highlightedIDs.size) && this.mode === Mode.IDLE) return;
        viewType.rayCaster.renderer.setFromCamera(viewType.rayCaster.mouseVector, viewType.camera);
        if (this.mode === Mode.DRAW) {
            const [intersection] = viewType.rayCaster.renderer
                .intersectObjects(this.views.perspective.scene.children, false);
            if (intersection) {
                const object = this.views.perspective.scene.getObjectByName('drawTemplate');
                const { x, y, z } = intersection.point;
                object.position.set(x, y, z);
            }
        } else {
            const { renderer } = this.views.perspective.rayCaster;
            const intersects = renderer.intersectObjects(this.getAllVisibleCuboids(), false);
            if (intersects.length !== 0 && !this.isPerspectiveBeingDragged) {
                const clientID = intersects[0].object.name;
                const castedClientID = +clientID;

                if (this.mode === Mode.SPLIT) {
                    const objectState = Number.isInteger(castedClientID) ? this.model.objects
                        .find((state: ObjectState) => state.clientID === castedClientID) : null;
                    this.stateToBeSplitted = objectState;
                    this.drawnObjects[castedClientID].cuboid.setColor(this.receiveShapeColor(objectState));
                } else if (this.mode === Mode.IDLE && !this.isCtrlDown) {
                    const intersectedClientID = intersects[0]?.object?.name || null;
                    const activeClientID = this.model.data.activeElement.clientID;
                    if (activeClientID !== null && !this.hoverNeedsUpdate) {
                        return;
                    }
                    this.hoverNeedsUpdate = false;

                    if (activeClientID !== intersectedClientID) {
                        const object = intersectedClientID ?
                            this.views.perspective.scene.getObjectByName(intersectedClientID) :
                            null;
                        if (intersectedClientID && object === undefined) return;

                        const numericClientID =
                            typeof intersectedClientID === 'string' ? +intersectedClientID : null;

                        this.dispatchEvent(
                            new CustomEvent('canvas.selected', {
                                bubbles: false,
                                cancelable: true,
                                detail: {
                                    clientID: numericClientID,
                                },
                            }),
                        );
                    }
                }
            } else if (this.mode === Mode.SPLIT && this.stateToBeSplitted) {
                const state = this.stateToBeSplitted;
                this.stateToBeSplitted = null;
                this.drawnObjects[state.clientID].cuboid.setColor(this.receiveShapeColor(state));
            }
        }
    };

    public render(): void {
        Object.keys(this.views).forEach((view: string): void => {
            const viewType = this.views[view as keyof Views];
            if (!(viewType.controls && viewType.camera && viewType.rayCaster)) return;

            this.resizeRendererToDisplaySize(view as ViewType, viewType);
            if (viewType.controls.enabled) {
                viewType.controls.update(this.clock.getDelta());
            } else {
                viewType.camera.updateProjectionMatrix();
            }
            viewType.renderer.render(viewType.scene, viewType.camera);
            if (view === ViewType.PERSPECTIVE && viewType.scene.children.length !== 0) {
                this.renderRayCaster(viewType);
            }
            if (this.activatedElementID !== null && view !== ViewType.PERSPECTIVE) {
                viewType.rayCaster.renderer.setFromCamera(viewType.rayCaster.mouseVector, viewType.camera);
                // First Scan
                if (this.action.scan === view) {
                    if (!(this.action.translation || this.action.resize || this.action.rotation.status)) {
                        this.initiateAction(view as ViewType, viewType);
                    }
                    // Action Operations
                    if (this.action.detected) {
                        if (this.action.translation) {
                            this.renderTranslateAction(view as ViewType, viewType);
                        } else if (this.action.resize) {
                            this.renderResizeAction(view as ViewType, viewType);
                        } else {
                            this.renderRotateAction(view as ViewType, viewType);
                        }
                    } else {
                        this.resetActions();
                    }
                }
            }
        });
    }

    private renderTranslateAction(view: ViewType, { camera, rayCaster }: RenderView): void {
        const { origin, pointerOrigin } = this.action.translation;
        const cuboid = this.selectedCuboid.perspective;
        const delta = orthographicDragDelta(camera, pointerOrigin, rayCaster.renderer.ray.origin);
        const position = cuboid.parent.worldToLocal(origin.clone().add(delta));
        if (position.equals(cuboid.position)) return;

        this.moveObject(position);
        this.focusSelectedCuboid(OrthographicFocusAlignment.CUBOID, view);
        this.updateCameraFrustumPlane(view);
    }

    private moveObject(position: THREE.Vector3): void {
        this.selectedCuboid.setPosition(position.x, position.y, position.z);
        this.selectedCuboid.updateResizeHelpers();
        this.updateRotationHelperPos();
    }

    private renderResizeAction(view: ViewType, { rayCaster }: RenderView): void {
        const cuboid = this.selectedCuboid;
        if (!cuboid) return;
        const resized = this.action.resize(rayCaster.renderer.ray);
        if (!resized || (resized.position.equals(cuboid.perspective.position) &&
            resized.scale.equals(cuboid.perspective.scale))) return;

        cuboid.setScale(resized.scale.x, resized.scale.y, resized.scale.z);
        this.moveObject(resized.position);
        this.focusSelectedCuboid(OrthographicFocusAlignment.CUBOID_POSITION);
        this.updateCameraFrustumPlane(view);
    }

    private static isLeft(a: any, b: any, c: any): boolean {
        // For reference
        // A
        // |\                // A = Rotation Center
        // | \               // B = Previous Frame Position
        // |  C              // C = Current Frame Position
        // B
        return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x) > 0;
    }

    private rotateCube(instance: CuboidModel, direction: number, view: ViewType): void {
        switch (view) {
            case ViewType.TOP:
                instance.perspective.rotateZ(direction);
                instance.top.rotateZ(direction);
                instance.side.rotateZ(direction);
                instance.front.rotateZ(direction);
                this.rotateCamera(direction, view);
                break;
            case ViewType.FRONT:
                instance.perspective.rotateX(direction);
                instance.top.rotateX(direction);
                instance.side.rotateX(direction);
                instance.front.rotateX(direction);
                this.rotateCamera(direction, view);
                break;
            case ViewType.SIDE:
                instance.perspective.rotateY(direction);
                instance.top.rotateY(direction);
                instance.side.rotateY(direction);
                instance.front.rotateY(direction);
                this.rotateCamera(direction, view);
                break;
            default:
        }
    }

    private rotateCamera(direction: any, view: ViewType): void {
        switch (view) {
            case ViewType.TOP:
                this.views.top.camera.rotateZ(direction);
                break;
            case ViewType.FRONT:
                this.views.front.camera.rotateZ(direction);
                break;
            case ViewType.SIDE:
                this.views.side.camera.rotateZ(direction);
                break;
            default:
        }
    }

    private focusSelectedCuboid(
        alignment = OrthographicFocusAlignment.CUBOID, skipView?: ViewType,
    ): void {
        const { position: center, rotation, scale: size } = this.selectedCuboid.perspective;
        this.focusOrthographicViews({ center, cuboid: { rotation, size } }, {
            alignment, skipView, preserveZoom: true, preserveClipping: true,
        });
    }

    private rotatePlane(direction: number, view: ViewType): void {
        const sceneTopPlane = this.views.top.scene.getObjectByName(Planes.TOP);
        const sceneSidePlane = this.views.side.scene.getObjectByName(Planes.SIDE);
        const sceneFrontPlane = this.views.front.scene.getObjectByName(Planes.FRONT);
        switch (view) {
            case ViewType.TOP:
                sceneTopPlane.rotateZ(direction);
                sceneSidePlane.rotateY(direction);
                sceneFrontPlane.rotateX(-direction);
                break;
            case ViewType.SIDE:
                sceneTopPlane.rotateY(direction);
                sceneSidePlane.rotateZ(direction);
                sceneFrontPlane.rotateY(direction);
                break;
            case ViewType.FRONT:
                sceneTopPlane.rotateX(direction);
                sceneSidePlane.rotateX(-direction);
                sceneFrontPlane.rotateZ(direction);
                break;
            default: {
                const { top: objectTopView, side: objectSideView, front: objectFrontView } = this.selectedCuboid;

                const quaternionSide = objectSideView.getObjectByName(consts.PLANE_ROTATION_HELPER)
                    .getWorldQuaternion(new THREE.Quaternion());
                const rotationSide = new THREE.Euler().setFromQuaternion(quaternionSide);

                const quaternionFront = objectFrontView.getObjectByName(consts.PLANE_ROTATION_HELPER)
                    .getWorldQuaternion(new THREE.Quaternion());
                const rotationFront = new THREE.Euler().setFromQuaternion(quaternionFront);

                const quaternionTop = objectTopView.getObjectByName(consts.PLANE_ROTATION_HELPER)
                    .getWorldQuaternion(new THREE.Quaternion());
                const rotationTop = new THREE.Euler().setFromQuaternion(quaternionTop);

                const coordinates = {
                    x: objectTopView.position.x,
                    y: objectTopView.position.y,
                    z: objectTopView.position.z,
                };

                sceneTopPlane.rotation.set(rotationTop.x, rotationTop.y, rotationTop.z);
                sceneSidePlane.rotation.set(rotationSide.x, rotationSide.y, rotationSide.z);
                sceneFrontPlane.rotation.set(rotationFront.x, rotationFront.y, rotationFront.z);

                this.translateReferencePlane(coordinates);
            }
        }
    }

    private renderRotateAction(view: ViewType, viewType: any): void {
        const { renderer } = viewType;
        const canvas = renderer.domElement;
        if (!canvas) return;

        const canvasCentre = {
            x: canvas.offsetLeft + canvas.offsetWidth / 2,
            y: canvas.offsetTop + canvas.offsetHeight / 2,
        };

        if (
            this.action.rotation.screenInit.x === this.action.rotation.screenMove.x &&
            this.action.rotation.screenInit.y === this.action.rotation.screenMove.y
        ) {
            return;
        }

        const startVector = {
            x: this.action.rotation.screenInit.x - canvasCentre.x,
            y: this.action.rotation.screenInit.y - canvasCentre.y,
        };
        const endVector = {
            x: this.action.rotation.screenMove.x - canvasCentre.x,
            y: this.action.rotation.screenMove.y - canvasCentre.y,
        };

        const startMagnitude = Math.sqrt(startVector.x ** 2 + startVector.y ** 2);
        const endMagnitude = Math.sqrt(endVector.x ** 2 + endVector.y ** 2);

        if (startMagnitude === 0 || endMagnitude === 0) {
            return;
        }

        const dotProduct = startVector.x * endVector.x + startVector.y * endVector.y;
        let angle = Math.acos(dotProduct / (startMagnitude * endMagnitude));

        if (Canvas3dViewImpl.isLeft(canvasCentre, this.action.rotation.screenInit, this.action.rotation.screenMove)) {
            angle = -angle;
        }

        this.action.rotation.recentMouseVector = this.views[view].rayCaster.mouseVector.clone();
        this.rotateCube(this.selectedCuboid, angle, view);
        this.rotatePlane(angle, view);

        this.selectedCuboid.updateResizeHelpers();
        this.updateRotationHelperPos();
        this.focusSelectedCuboid();
        this.updateCameraFrustumPlane();

        this.action.rotation.screenInit.x = this.action.rotation.screenMove.x;
        this.action.rotation.screenInit.y = this.action.rotation.screenMove.y;
    }

    private initiateAction(view: ViewType, viewType: RenderView): void {
        const { clientID } = this.model.data.activeElement;
        const { cuboid, data } = this.drawnObjects[+clientID] || {};
        if (!data || !cuboid || data.lock) return;

        const resize = cuboid.beginResize(view, viewType.rayCaster.renderer);
        if (resize) {
            this.action.detected = true;
            this.views.top.controls.enabled = false;
            this.views.side.controls.enabled = false;
            this.views.front.controls.enabled = false;
            this.action.resize = resize;
            return;
        }

        const intersectsHelperRotation = viewType.rayCaster.renderer.intersectObjects(
            cuboid[view].parent.children
                .filter((child: THREE.Object3D) => child.name.startsWith(consts.ROTATION_HELPER_NAME)),
            false,
        );
        if (intersectsHelperRotation.length !== 0) {
            this.action.rotation.helper = viewType.rayCaster.mouseVector.clone();
            this.action.rotation.status = true;
            this.action.detected = true;
            this.views.top.controls.enabled = false;
            this.views.side.controls.enabled = false;
            this.views.front.controls.enabled = false;
            return;
        }

        const intersectsBox = viewType.rayCaster.renderer.intersectObjects([cuboid[view]], false);
        if (intersectsBox.length !== 0 && !data.pinned) {
            this.action.translation = {
                origin: cuboid[view].getWorldPosition(new THREE.Vector3()),
                // Keep the grab point fixed when the camera zoom changes.
                pointerOrigin: viewType.rayCaster.renderer.ray.origin.clone(),
            };
            this.action.detected = true;
            this.views.top.controls.enabled = false;
            this.views.side.controls.enabled = false;
            this.views.front.controls.enabled = false;
        }
    }

    public cameraControl(action: CameraAction): void {
        const { controls } = this.views.perspective;
        if (!controls) return;

        switch (action) {
            case CameraAction.ROTATE_RIGHT:
                controls.rotate(0.1 * THREE.MathUtils.DEG2RAD * this.speed, 0, true);
                break;
            case CameraAction.ROTATE_LEFT:
                controls.rotate(-0.1 * THREE.MathUtils.DEG2RAD * this.speed, 0, true);
                break;
            case CameraAction.ROTATE_UP:
                controls.rotate(0, -0.05 * THREE.MathUtils.DEG2RAD * this.speed, true);
                break;
            case CameraAction.ROTATE_DOWN:
                controls.rotate(0, 0.05 * THREE.MathUtils.DEG2RAD * this.speed, true);
                break;
            case CameraAction.ZOOM_IN:
                controls.dolly(consts.DOLLY_FACTOR, true);
                break;
            case CameraAction.ZOOM_OUT:
                controls.dolly(-consts.DOLLY_FACTOR, true);
                break;
            case CameraAction.MOVE_LEFT:
                controls.truck(-0.01 * this.speed, 0, true);
                break;
            case CameraAction.MOVE_RIGHT:
                controls.truck(0.01 * this.speed, 0, true);
                break;
            case CameraAction.MOVE_UP:
                controls.truck(0, -0.01 * this.speed, true);
                break;
            case CameraAction.MOVE_DOWN:
                controls.truck(0, 0.01 * this.speed, true);
                break;
            default:
                throw new Error(`Unexpected camera action: ${action}`);
        }
    }

    public html(): ViewsDOM {
        return {
            perspective: this.views.perspective.renderer.domElement,
            top: this.views.top.renderer.domElement,
            side: this.views.side.renderer.domElement,
            front: this.views.front.renderer.domElement,
        };
    }
}
