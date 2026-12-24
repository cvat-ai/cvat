// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import * as THREE from 'three';
import { CuboidModel } from './cuboid';
import { ViewType } from './canvas3dModel';
import type { OrthographicFocusTarget } from './canvas3dView';

const ISSUE_CUBOID_COLOR = 'red';
const ISSUE_CUBOID_OPACITY = 20;

export interface IssueCuboid {
    id: number;
    position: number[];
    previewPosition?: number[];
    highlighted: boolean;
    resizable: boolean;
}

export function applyIssueCuboidStyle(cuboid: CuboidModel): void {
    cuboid.setColor(ISSUE_CUBOID_COLOR);
    cuboid.setOpacity(ISSUE_CUBOID_OPACITY);
    cuboid.setOrientationVisibility({ x: false, y: false, z: false });
}

// Use the annotation cuboid format: center, Euler rotation, dimensions, and seven reserved values.
// Point issues continue to use [x, y, z]. Both live in the shared Issue.position field.
export function isIssueCuboid(position: number[] | null | undefined): boolean {
    return Array.isArray(position) && position.length === 16 && position.every(Number.isFinite) &&
        position.slice(6, 9).every((value) => value > 0);
}

export function isIssuePoint(position: number[] | null | undefined): boolean {
    return Array.isArray(position) && position.length === 3 && position.every(Number.isFinite);
}

export function focusTargetFromIssuePosition(position: number[]): OrthographicFocusTarget | null {
    if (!isIssuePoint(position) && !isIssueCuboid(position)) return null;

    const [x, y, z, rotationX, rotationY, rotationZ, width, height, depth] = position;
    const center = { x, y, z };
    return position.length === 3 ? { center } : {
        center,
        cuboid: {
            rotation: { x: rotationX, y: rotationY, z: rotationZ },
            size: { x: width, y: height, z: depth },
        },
    };
}

export class IssueCuboids {
    private cuboids = new Map<number, CuboidModel>();
    private scenes: Record<ViewType, THREE.Scene>;

    public constructor(scenes: Record<ViewType, THREE.Scene>) {
        this.scenes = scenes;
    }

    public get(id: number | null): CuboidModel | undefined {
        return this.cuboids.get(id);
    }

    public setup(regions: IssueCuboid[], activeID: number | null): void {
        const ids = new Set(regions.map((region) => region.id));
        for (const [id, cuboid] of this.cuboids) {
            if (!ids.has(id)) {
                Object.values(ViewType).forEach((view) => cuboid[view].removeFromParent());
                cuboid.dispose();
                this.cuboids.delete(id);
            }
        }
        for (const region of regions) {
            if (!isIssueCuboid(region.position)) continue;
            let cuboid = this.cuboids.get(region.id);
            if (!cuboid) {
                cuboid = new CuboidModel('line', ISSUE_CUBOID_COLOR);
                cuboid.setName(`cvat-issue-cuboid-${region.id}`);
                applyIssueCuboidStyle(cuboid);
                for (const view of Object.values(ViewType)) {
                    if (view !== ViewType.PERSPECTIVE) cuboid[view].add(cuboid.wireframe.clone());
                    this.scenes[view].children[0].add(cuboid[view]);
                }
                const material = cuboid.perspective.material as THREE.MeshBasicMaterial;
                material.depthWrite = false;
                material.depthTest = false;
                this.cuboids.set(region.id, cuboid);
            }
            const position = isIssueCuboid(region.previewPosition) ? region.previewPosition : region.position;
            cuboid.setPosition(position[0], position[1], position[2]);
            cuboid.setRotation(position[3], position[4], position[5]);
            cuboid.setScale(position[6], position[7], position[8]);
            cuboid.setColor(region.highlighted ? 'yellow' : ISSUE_CUBOID_COLOR);
            for (const view of Object.values(ViewType)) {
                cuboid[view].updateMatrixWorld(true);
                if (view !== ViewType.PERSPECTIVE) {
                    cuboid.setResizeHelpers(view, region.id === activeID && region.resizable, false);
                }
            }
            cuboid.updateResizeHelpers();
        }
    }

    public pick(raycaster: THREE.Raycaster, view: ViewType, preferredID: number | null): number | null {
        const meshes = [...this.cuboids.values()].map((cuboid) => cuboid[view]);
        const preferredMesh = this.get(preferredID)?.[view];
        const hits = raycaster.intersectObjects(meshes, false);
        const hit = hits.find(({ object }) => object === preferredMesh) ?? hits[0];
        return hit ? Number(hit.object.name.replace('cvat-issue-cuboid-', '')) : null;
    }

    public clear(): void {
        this.setup([], null);
    }
}
