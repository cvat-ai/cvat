// Copyright (C) 2021-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import * as THREE from 'three';
import { LineMaterial } from 'three/examples/jsm/lines/LineMaterial';
import { LineSegments2 } from 'three/examples/jsm/lines/LineSegments2';
import { LineSegmentsGeometry } from 'three/examples/jsm/lines/LineSegmentsGeometry';
import { OrientationVisibility, ViewType } from './canvas3dModel';
import constants from './consts';
import getCircleTexture from './controlPointTexture';
import { disposeObject3D, disposeObjectResources } from './utils';

// Draw issue regions before annotation outlines and translucent fills (default order 0).
export const CUBOID_RENDER_ORDER = {
    issue: -2,
    outline: -1,
    groundTruth: 2,
} as const;

const OCCLUDED_DASH_SIZE = 0.05;
// Match the 2D canvas ratio between Ground Truth dots and occluded dashes (1:5).
const GROUND_TRUTH_DASH_SIZE = OCCLUDED_DASH_SIZE / 5;
const GROUND_TRUTH_LINE_WIDTH = 1.25;

export const CUBOID_SIDE_PLANE_ANGLES = [-Math.PI / 2, 0, Math.PI] as const;

export interface Indexable {
    [key: string]: any;
}

export interface ObjectArrowHelper {
    x: THREE.ArrowHelper;
    y: THREE.ArrowHelper;
    z: THREE.ArrowHelper;
}

export function cuboidToPoints(position: THREE.Vector3, rotation: THREE.Euler, size: THREE.Vector3): number[] {
    return [
        position.x, position.y, position.z,
        rotation.x, rotation.y, rotation.z,
        size.x, size.y, size.z,
        0, 0, 0, 0, 0, 0, 0,
    ];
}

function makeCornerPointsMatrix(x: number, y: number, z: number): number[][] {
    return ([
        [1 * x, 1 * y, 1 * z],
        [1 * x, 1 * y, -1 * z],
        [1 * x, -1 * y, 1 * z],
        [1 * x, -1 * y, -1 * z],
        [-1 * x, 1 * y, 1 * z],
        [-1 * x, 1 * y, -1 * z],
        [-1 * x, -1 * y, 1 * z],
        [-1 * x, -1 * y, -1 * z],
    ]);
}

export function cuboidCorners(points: number[]): THREE.Vector3[] {
    const [x, y, z, rotationX, rotationY, rotationZ, width, height, depth] = points;
    const center = new THREE.Vector3(x, y, z);
    const rotation = new THREE.Euler(rotationX, rotationY, rotationZ);
    return makeCornerPointsMatrix(width / 2, height / 2, depth / 2)
        .map((corner) => new THREE.Vector3().fromArray(corner).applyEuler(rotation).add(center));
}

export type CuboidResize = (ray: THREE.Ray) => { position: THREE.Vector3; scale: THREE.Vector3 } | null;

export const CUBOID_EDGES = [
    [0, 1], [0, 2], [0, 4],
    [1, 3], [1, 5],
    [2, 3], [2, 6],
    [3, 7],
    [4, 5], [4, 6],
    [5, 7],
    [6, 7],
] as const;

export const CUBOID_DEPTH_AXES = {
    [ViewType.TOP]: 2, // z
    [ViewType.SIDE]: 1, // y
    [ViewType.FRONT]: 0, // x
    [ViewType.PERSPECTIVE]: null,
} as const;

function resizeHelperPoints(hiddenAxis: number): THREE.Vector3[] {
    const corners = makeCornerPointsMatrix(1, 1, 1).map((point) => new THREE.Vector3().fromArray(point));
    const sidePoints = CUBOID_EDGES
        .filter(([first, second]) => (
            corners[first].getComponent(hiddenAxis) === corners[second].getComponent(hiddenAxis)
        ))
        .map(([first, second]) => corners[first].clone().add(corners[second]).multiplyScalar(0.5));
    return [...corners, ...sidePoints];
}

const RESIZE_HELPER_POINTS = [resizeHelperPoints(0), resizeHelperPoints(1), resizeHelperPoints(2)];

export const CUBOID_FACES = [
    [0, 1, 3, 2], [4, 5, 7, 6],
    [0, 1, 5, 4], [2, 3, 7, 6],
    [0, 2, 6, 4], [1, 3, 7, 5],
] as const;

export class CuboidModel {
    public perspective: THREE.Mesh;
    public top: THREE.Mesh;
    public side: THREE.Mesh;
    public front: THREE.Mesh;
    public wireframe: THREE.LineSegments<THREE.EdgesGeometry, THREE.LineBasicMaterial> | LineSegments2;
    public readonly isGroundTruth: boolean;
    private resizeHelpers: Partial<Record<ViewType, THREE.Sprite[]>> = {};

    public orientationArrows: Record<ViewType, ObjectArrowHelper> = {
        [ViewType.PERSPECTIVE]: null,
        [ViewType.TOP]: null,
        [ViewType.SIDE]: null,
        [ViewType.FRONT]: null,
    };

    public constructor(outline: 'line' | 'dashed', outlineColor: string, isGroundTruth = false) {
        this.isGroundTruth = isGroundTruth;
        const geometry = new THREE.BoxGeometry(1, 1, 1);
        const material = new THREE.MeshBasicMaterial({
            color: 0x00ff00,
            wireframe: false,
            transparent: true,
            opacity: 0.4,
        });

        this.perspective = new THREE.Mesh(geometry, material);
        const edges = new THREE.EdgesGeometry(geometry);
        if (isGroundTruth) {
            // Center dashes on the corners so opposite edges line up in orthographic views.
            material.depthWrite = false;
            this.wireframe = new LineSegments2(
                new LineSegmentsGeometry().fromEdgesGeometry(edges),
                new LineMaterial({
                    color: outlineColor,
                    linewidth: GROUND_TRUTH_LINE_WIDTH,
                    dashed: true,
                    dashSize: GROUND_TRUTH_DASH_SIZE,
                    dashOffset: GROUND_TRUTH_DASH_SIZE / 2,
                    gapSize: GROUND_TRUTH_DASH_SIZE,
                    depthTest: false,
                    depthWrite: false,
                }),
            );
            edges.dispose();
        } else {
            this.wireframe = new THREE.LineSegments(
                edges,
                outline === 'line' ? new THREE.LineBasicMaterial({ color: outlineColor, linewidth: 4 }) :
                    new THREE.LineDashedMaterial({
                        color: outlineColor, dashSize: OCCLUDED_DASH_SIZE, gapSize: OCCLUDED_DASH_SIZE,
                    }),
            );
        }
        this.wireframe.computeLineDistances();
        this.wireframe.material.transparent = true;
        this.wireframe.renderOrder = isGroundTruth ? CUBOID_RENDER_ORDER.groundTruth : CUBOID_RENDER_ORDER.outline;
        this.perspective.add(this.wireframe);

        this.top = new THREE.Mesh(geometry, material);
        this.side = new THREE.Mesh(geometry, material);
        this.front = new THREE.Mesh(geometry, material);

        [ViewType.PERSPECTIVE, ViewType.TOP, ViewType.SIDE, ViewType.FRONT].forEach((view): void => {
            if (isGroundTruth && view !== ViewType.PERSPECTIVE) {
                this[view].add(this.wireframe.clone());
            }
            this.orientationArrows[view] = this.createArrows();
            Object.values(this.orientationArrows[view]).forEach((arrow) => {
                this[view].add(arrow);
            });
        });

        const planeTop = new THREE.Mesh(
            new THREE.PlaneGeometry(1, 1, 1, 1),
            new THREE.MeshBasicMaterial({
                color: 0xff0000,
                visible: false,
            }),
        );

        const planeSide = new THREE.Mesh(
            new THREE.PlaneGeometry(1, 1, 1, 1),
            new THREE.MeshBasicMaterial({
                color: 0xff0000,
                visible: false,
            }),
        );

        const planeFront = new THREE.Mesh(
            new THREE.PlaneGeometry(1, 1, 1, 1),
            new THREE.MeshBasicMaterial({
                color: 0xff0000,
                visible: false,
            }),
        );

        this.top.add(planeTop);
        planeTop.rotation.set(0, 0, 0);
        planeTop.position.set(0, 0, 0.5);
        planeTop.name = constants.PLANE_ROTATION_HELPER;

        this.side.add(planeSide);
        planeSide.rotation.set(...CUBOID_SIDE_PLANE_ANGLES);
        planeTop.position.set(0, 0.5, 0);
        planeSide.name = constants.PLANE_ROTATION_HELPER;

        this.front.add(planeFront);
        planeFront.rotation.set(0, Math.PI / 2, 0);
        planeTop.position.set(0.5, 0, 0);
        planeFront.name = constants.PLANE_ROTATION_HELPER;
    }

    private createArrows(): ObjectArrowHelper {
        return {
            x: new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), new THREE.Vector3(0.5, 0, 0), 1, 0xff0000),
            y: new THREE.ArrowHelper(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0.5, 0), 1, 0x00ff00),
            z: new THREE.ArrowHelper(new THREE.Vector3(0, 0, 1), new THREE.Vector3(0, 0, 0.5), 1, 0x0000ff),
        };
    }

    public getRotationHelperPosition(viewType: ViewType, helperSize: number): THREE.Vector3 {
        const mesh = this[viewType];
        const offset = helperSize * constants.ROTATION_HELPER_OFFSET_FACTOR;
        const position = viewType === ViewType.TOP ?
            new THREE.Vector3(0, mesh.scale.y / 2 + offset, 0) :
            new THREE.Vector3(0, 0, mesh.scale.z / 2 + offset);
        return position.applyQuaternion(mesh.quaternion).add(mesh.position);
    }

    private getResizeHelperPositions(view: ViewType, hiddenAxis: number): THREE.Vector3[] {
        const mesh = this[view];
        mesh.updateMatrix();
        return RESIZE_HELPER_POINTS[hiddenAxis]
            .map((point) => point.clone().multiplyScalar(0.5).applyMatrix4(mesh.matrix));
    }

    public setResizeHelpers(view: ViewType, visible: boolean, depthTest = true): void {
        const helpers = this.resizeHelpers[view];
        if (visible && !helpers) {
            const hiddenAxis = CUBOID_DEPTH_AXES[view];
            if (hiddenAxis === null) return;

            const material = new THREE.SpriteMaterial({
                color: '#ff0000',
                depthTest,
                map: getCircleTexture,
            });
            this.resizeHelpers[view] = this.getResizeHelperPositions(view, hiddenAxis).map((position, index) => {
                const helper = new THREE.Sprite(material);
                helper.renderOrder = Number.MAX_SAFE_INTEGER;
                helper.name = `${constants.RESIZE_HELPER_NAME}_${index}`;
                helper.position.copy(position);
                this[view].parent.add(helper);
                return helper;
            });
        } else if (!visible && helpers) {
            helpers.forEach((helper) => helper.removeFromParent());
            helpers[0].material.dispose();
            delete this.resizeHelpers[view];
        }
    }

    public updateResizeHelpers(): void {
        for (const [view, helpers] of Object.entries(this.resizeHelpers)) {
            const hiddenAxis = CUBOID_DEPTH_AXES[view as ViewType];
            if (hiddenAxis === null) continue;
            const positions = this.getResizeHelperPositions(view as ViewType, hiddenAxis);
            helpers.forEach((helper, index) => helper.position.copy(positions[index]));
        }
    }

    public resizeDirection(view: ViewType, raycaster: THREE.Raycaster): THREE.Vector2 | null {
        const helpers = this.resizeHelpers[view];
        const hiddenAxis = CUBOID_DEPTH_AXES[view];
        if (!helpers || hiddenAxis === null) return null;
        const [hit] = raycaster.intersectObjects(helpers, false);
        if (!hit) return null;

        const signs = RESIZE_HELPER_POINTS[hiddenAxis][helpers.findIndex((helper) => helper === hit.object)];
        let horizontal = signs.x;
        if (view === ViewType.FRONT) {
            horizontal = signs.y;
        } else if (view === ViewType.SIDE) {
            horizontal = -signs.x;
        }
        const vertical = view === ViewType.TOP ? signs.y : signs.z;
        return new THREE.Vector2(horizontal, -vertical);
    }

    public beginResize(view: ViewType, raycaster: THREE.Raycaster): CuboidResize | null {
        const helpers = this.resizeHelpers[view];
        const hiddenAxis = CUBOID_DEPTH_AXES[view];
        if (!helpers || hiddenAxis === null) return null;
        const [hit] = raycaster.intersectObjects(helpers, false);
        if (!hit) return null;

        const helperIndex = helpers.findIndex((helper) => helper === hit.object);
        const signs = RESIZE_HELPER_POINTS[hiddenAxis][helperIndex];
        const cuboid = this[view];
        const position = cuboid.position.clone();
        const size = cuboid.scale.clone();
        const rotation = cuboid.quaternion.clone();
        const parentInverse = cuboid.parent.matrixWorld.clone().invert();
        const pointerOrigin = raycaster.ray.origin.clone().applyMatrix4(parentInverse);
        const inverseRotation = rotation.clone().invert();
        const normal = raycaster.ray.direction.clone()
            .transformDirection(parentInverse).applyQuaternion(inverseRotation);

        return (ray) => {
            const offset = ray.origin.clone().applyMatrix4(parentInverse).sub(pointerOrigin)
                .applyQuaternion(inverseRotation);
            // Project the pointer offset onto the local face.
            offset.addScaledVector(normal, -offset.getComponent(hiddenAxis) / normal.getComponent(hiddenAxis));
            offset.setComponent(hiddenAxis, 0);
            for (let axis = 0; axis < 3; axis++) {
                if (signs.getComponent(axis) === 0) {
                    offset.setComponent(axis, 0);
                }
            }

            const scale = size.clone().add(offset.clone().multiply(signs));
            if (scale.toArray().some((dimension) => !Number.isFinite(dimension) || dimension <= 0)) return null;

            // Moving the center by half the offset keeps the opposite side fixed.
            return { position: offset.multiplyScalar(0.5).applyQuaternion(rotation).add(position), scale };
        };
    }

    public setOrientationVisibility(orientationVisibility: OrientationVisibility): void {
        [ViewType.PERSPECTIVE, ViewType.TOP, ViewType.SIDE, ViewType.FRONT].forEach((view): void => {
            Object.entries(this.orientationArrows[view]).forEach(([axis, arrow]) => {
                // eslint-disable-next-line no-param-reassign
                arrow.visible = !this.isGroundTruth && orientationVisibility[axis];
            });
        });
    }

    public setPosition(x: number, y: number, z: number): void {
        [ViewType.PERSPECTIVE, ViewType.TOP, ViewType.SIDE, ViewType.FRONT].forEach((view): void => {
            (this as Indexable)[view].position.set(x, y, z);
        });
    }

    public setScale(x: number, y: number, z: number): void {
        [ViewType.PERSPECTIVE, ViewType.TOP, ViewType.SIDE, ViewType.FRONT].forEach((view): void => {
            (this as Indexable)[view].scale.set(x, y, z);

            // Arrow direction specifies its local Y axis, where it points to.
            // When we change its direction to align with the X or Z axis,
            // the arrow’s local coordinate system rotates accordingly.
            // To maintain correct proportions, we apply the X or Z scaling of the cuboid
            // to the arrow's Y axis (its original forward direction).
            const xscale = 1.0 / x;
            const yscale = 1.0 / y;
            const zscale = 1.0 / z;
            this.orientationArrows[view].x.scale.set(yscale, xscale, zscale);
            this.orientationArrows[view].y.scale.set(xscale, yscale, zscale);
            this.orientationArrows[view].z.scale.set(xscale, zscale, yscale);
        });
    }

    public setRotation(x: number, y: number, z: number): void {
        [ViewType.PERSPECTIVE, ViewType.TOP, ViewType.SIDE, ViewType.FRONT].forEach((view): void => {
            (this as Indexable)[view].rotation.set(x, y, z);
        });
    }

    public setName(clientId: any): void {
        [ViewType.PERSPECTIVE, ViewType.TOP, ViewType.SIDE, ViewType.FRONT].forEach((view): void => {
            (this as Indexable)[view].name = clientId;
        });
    }

    public setColor(color: string): void {
        this.setOutlineColor(color);
        [ViewType.PERSPECTIVE, ViewType.TOP, ViewType.SIDE, ViewType.FRONT].forEach((view): void => {
            ((this as Indexable)[view].material as THREE.MeshBasicMaterial).color.set(color);
        });
    }

    public setOutlineColor(color: string): void {
        this.wireframe.material.color.set(color);
    }

    public setOpacity(opacity: number): void {
        if (this.isGroundTruth) {
            (this.perspective.material as THREE.MeshBasicMaterial).opacity = 0;
            return;
        }
        [ViewType.PERSPECTIVE, ViewType.TOP, ViewType.SIDE, ViewType.FRONT].forEach((view): void => {
            ((this as Indexable)[view].material as THREE.MeshBasicMaterial).opacity = opacity / 100;
        });
    }

    public dispose(): void {
        for (const view of Object.keys(this.resizeHelpers) as ViewType[]) this.setResizeHelpers(view, false);
        disposeObject3D(this.perspective);
        disposeObject3D(this.top);
        disposeObject3D(this.side);
        disposeObject3D(this.front);

        this.perspective = null;
        this.top = null;
        this.side = null;
        this.front = null;
        this.wireframe = null;
        this.orientationArrows = {
            [ViewType.PERSPECTIVE]: null,
            [ViewType.TOP]: null,
            [ViewType.SIDE]: null,
            [ViewType.FRONT]: null,
        };
    }
}

export function createCuboidEdges(instance: THREE.Mesh): THREE.LineSegments {
    const geometry = new THREE.EdgesGeometry(instance.geometry);
    const edges = new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({ color: '#ffffff', linewidth: 3 }));
    edges.material.transparent = true;
    edges.renderOrder = CUBOID_RENDER_ORDER.outline;
    edges.name = constants.CUBOID_EDGE_NAME;
    instance.add(edges);
    return edges;
}

export function removeCuboidEdges(instance: THREE.Mesh): void {
    const edges = instance.getObjectByName(constants.CUBOID_EDGE_NAME) as THREE.LineSegments;
    if (edges) {
        instance.remove(edges);
        disposeObjectResources(edges);
    }
}

export function createRotationHelper(cuboid: CuboidModel, viewType: ViewType): void {
    if ([ViewType.TOP, ViewType.SIDE, ViewType.FRONT].includes(viewType)) {
        const rotationHelper = new THREE.Sprite(new THREE.SpriteMaterial({
            color: '#33b864',
            opacity: 1,
            map: getCircleTexture,
        }));
        rotationHelper.renderOrder = Number.MAX_SAFE_INTEGER;
        rotationHelper.name = constants.ROTATION_HELPER_NAME;
        cuboid[viewType].parent.add(rotationHelper);
    }
}

export function removeRotationHelper(instance: THREE.Mesh): void {
    const helper = instance.parent.getObjectByName(constants.ROTATION_HELPER_NAME);
    if (helper) {
        instance.parent.remove(helper);
        if ((helper as THREE.Sprite).material) {
            const material = (helper as THREE.Sprite).material as THREE.SpriteMaterial;
            material.dispose();
        }
    }
}
