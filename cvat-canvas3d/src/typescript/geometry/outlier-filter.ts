// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import * as THREE from 'three';

export type OutlierFilter = (points: readonly THREE.Vector3[]) => THREE.Vector3[];

const MAX_DENSITY_SAMPLES = 256;
const NEIGHBOR_DISTANCE_MULTIPLIER = 3;
const MAX_COMPONENT_FRACTION = 0.01;
const MAX_OUTLIER_FRACTION = 0.02;

function cellKey(x: number, y: number, z: number): string {
    return `${x},${y},${z}`;
}

/** Estimate spacing using the median distance to a nearest distinct position for samples across the input array. */
function typicalNeighborDistance(points: readonly THREE.Vector3[]): number {
    const sampleCount = Math.min(points.length, MAX_DENSITY_SAMPLES);
    const sampleStep = points.length / sampleCount;
    const distances: number[] = [];

    // Each sample scans all points, requiring up to MAX_DENSITY_SAMPLES * points.length comparisons.
    // This is acceptable for analyzing particular cuboid regions
    // but should not be used unconditionally for large point clouds.
    for (let sample = 0; sample < sampleCount; sample++) {
        const index = Math.floor(sample * sampleStep);
        let nearest = Infinity;

        points.forEach((point, neighborIndex) => {
            if (index === neighborIndex) return;
            const distance = points[index].distanceToSquared(point);
            if (distance > 0 && distance < nearest) {
                nearest = distance;
            }
        });
        distances.push(Math.sqrt(nearest));
    }
    // Sorting at most 256 values keeps median selection code simple;
    // a selection algorithm could avoid the full sort if needed later for bigger sets.
    distances.sort((a, b) => a - b);

    return distances[Math.floor(distances.length / 2)];
}

/**
 * Remove the smallest disconnected point groups, within the removal limit, using a radius derived from point spacing.
 *
 * @param points - Candidate points in a common coordinate frame.
 * @returns The retained points, or a copy of the input when the density or removal limits do not support filtering.
 */
export const filterDensityOutliers: OutlierFilter = (points) => {
    // total max number of points that can be removed as outliers
    const maxRemoved = Math.floor(points.length * MAX_OUTLIER_FRACTION);
    // don't remove outlier groups if they occupy a significant fraction of the points
    const maxComponentSize = Math.floor(points.length * MAX_COMPONENT_FRACTION);

    if (points.length < 3 || !maxRemoved) return [...points];

    const typicalDistance = typicalNeighborDistance(points);
    const neighborRadius = typicalDistance * NEIGHBOR_DISTANCE_MULTIPLIER;
    if (!Number.isFinite(neighborRadius) || neighborRadius === 0) return [...points];

    const neighborRadiusSquared = neighborRadius ** 2;
    // build spatial index to accelerate neighbor searches
    const cellSide = neighborRadius;
    const cells = new Map<string, Set<number>>();
    const cellCoordinates = (point: THREE.Vector3): [number, number, number] => [
        Math.floor(point.x / cellSide),
        Math.floor(point.y / cellSide),
        Math.floor(point.z / cellSide),
    ];
    points.forEach((point, index) => {
        const key = cellKey(...cellCoordinates(point));
        const cell = cells.get(key);
        if (cell) {
            cell.add(index);
        } else {
            cells.set(key, new Set([index]));
        }
    });

    const visited = new Uint8Array(points.length);
    // Each component contains indexes of points connected by neighbor-radius links.
    const components: number[][] = [];
    for (let start = 0; start < points.length; start++) {
        if (visited[start]) continue;

        const component = [start];
        visited[start] = 1;
        // remove handled points from the index
        cells.get(cellKey(...cellCoordinates(points[start]))).delete(start);
        for (let index = 0; index < component.length; index++) {
            const point = points[component[index]];
            const [x, y, z] = cellCoordinates(point);
            // search only the 27 cells surrounding the current point's cell, including the cell itself
            for (let dx = -1; dx <= 1; dx++) {
                for (let dy = -1; dy <= 1; dy++) {
                    for (let dz = -1; dz <= 1; dz++) {
                        const cell = cells.get(cellKey(x + dx, y + dy, z + dz));
                        if (!cell) continue;

                        for (const neighbor of cell) {
                            if (point.distanceToSquared(points[neighbor]) <= neighborRadiusSquared) {
                                visited[neighbor] = 1;
                                component.push(neighbor);
                                cell.delete(neighbor);
                            }
                        }
                    }
                }
            }
        }
        components.push(component);
    }

    const candidates = components.filter((component) => component.length <= maxComponentSize)
        .sort((a, b) => a.length - b.length);
    const excluded = new Set<number>();
    for (const component of candidates) {
        if (excluded.size + component.length > maxRemoved) break;

        component.forEach((index) => excluded.add(index));
    }

    return points.filter((_, index) => !excluded.has(index));
};
