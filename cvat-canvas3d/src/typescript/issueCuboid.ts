// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import * as THREE from 'three';
import { CUBOID_RENDER_ORDER, CuboidModel } from './cuboid';
import { ViewType } from './canvas3dModel';
import type { OrthographicFocusTarget } from './canvas3dView';

export const ISSUE_PATTERN = {
    spacing: 14,
    stripesPerLongestEdge: 9,
    strokeWidth: 1,
    opacity: 0.55,
    color: 'red',
    highlightColor: 'yellow',
} as const;

export interface IssueCuboid {
    id: number;
    position: number[];
    previewPosition?: number[];
    highlighted: boolean;
    resizable: boolean;
}

export function applyIssueCuboidStyle(cuboid: CuboidModel): void {
    cuboid.setColor(ISSUE_PATTERN.color);
    const { perspective, wireframe } = cuboid;
    const material = perspective.material as THREE.MeshBasicMaterial;
    material.depthWrite = false;
    material.opacity = 1;
    wireframe.visible = false;
    for (const view of Object.values(ViewType)) {
        const mesh = cuboid[view];
        mesh.renderOrder = CUBOID_RENDER_ORDER.issue;
    }
    material.onBeforeCompile = (shader) => {
        const varying = 'varying float hatchPhase;\nvarying vec2 faceUV;\n';
        // Use the physical face dimensions to keep a 45° hatch on elongated cuboids.
        const vertexShader = varying + shader.vertexShader.replace('#include <uv_vertex>', `
            faceUV = uv;
            vec3 size = vec3(length(modelMatrix[0].xyz), length(modelMatrix[1].xyz), length(modelMatrix[2].xyz));
            vec3 local = position * size;
            // Keep Z vertical and orient the horizontal axis consistently around the sides.
            vec2 face = abs(normal.z) > 0.5
                ? vec2(local.x * normal.z, local.y)
                : vec2(dot(local.xy, vec2(-normal.y, normal.x)), local.z);
            float longestEdge = max(size.x, max(size.y, size.z));
            hatchPhase = (face.x - face.y) * float(${ISSUE_PATTERN.stripesPerLongestEdge}) / longestEdge;
        `);
        const fragmentShader = varying + shader.fragmentShader.replace('#include <alphamap_fragment>', `
            // Fade to average coverage as the stripe period approaches one pixel.
            const vec2 fadeRange = vec2(0.25, 0.75);
            const float minDerivative = 1e-6;
            float width = float(${ISSUE_PATTERN.strokeWidth}) / float(${ISSUE_PATTERN.spacing});
            float pixel = max(fwidth(hatchPhase), minDerivative);
            float stripe = abs(fract(hatchPhase) - 0.5);
            float hatch = clamp(0.5 + (0.5 * width - stripe) / pixel, 0.0, min(1.0, width / pixel));
            hatch = mix(hatch, width, smoothstep(fadeRange.x, fadeRange.y, pixel));
            // Draw only the edges of visible faces without writing issue depth over annotations.
            vec2 edge = min(faceUV, 1.0 - faceUV) / max(fwidth(faceUV), vec2(minDerivative));
            float border = 1.0 - smoothstep(0.0, 1.0, min(edge.x, edge.y));
            diffuseColor.a *= mix(hatch * ${ISSUE_PATTERN.opacity}, 1.0, border);
        `);
        Object.assign(shader, { vertexShader, fragmentShader });
    };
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
                cuboid = new CuboidModel('line', ISSUE_PATTERN.color);
                cuboid.setName(`cvat-issue-cuboid-${region.id}`);
                applyIssueCuboidStyle(cuboid);
                for (const view of Object.values(ViewType)) {
                    this.scenes[view].children[0].add(cuboid[view]);
                }
                this.cuboids.set(region.id, cuboid);
            }
            const position = isIssueCuboid(region.previewPosition) ? region.previewPosition : region.position;
            cuboid.setPosition(position[0], position[1], position[2]);
            cuboid.setRotation(position[3], position[4], position[5]);
            cuboid.setScale(position[6], position[7], position[8]);
            cuboid.setColor(region.highlighted ? ISSUE_PATTERN.highlightColor : ISSUE_PATTERN.color);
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
