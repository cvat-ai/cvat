// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import * as THREE from 'three';

/**
 * Fit an upright cuboid to world-space points with the given Z-axis rotation.
 * The first nine returned values are
 * `[centerX, centerY, centerZ, rotationX, rotationY, rotationZ, sizeX, sizeY, sizeZ]`,
 * followed by seven zeros for the annotation format.
 *
 * @param pointsToFit - Points to fit in world coordinates.
 * @param rotationZ - Z-axis rotation in radians.
 * @returns Fitted cuboid values with zero X and Y rotations, or null if there are no points.
 */
export function buildFittedCuboid(pointsToFit: readonly THREE.Vector3[], rotationZ: number): number[] | null {
    const zRotation = new THREE.Quaternion().setFromEuler(new THREE.Euler(0, 0, rotationZ));
    const inverseZRotation = zRotation.clone().invert();
    const bounds = new THREE.Box3();
    const rotatedPoint = new THREE.Vector3();

    for (const point of pointsToFit) {
        bounds.expandByPoint(rotatedPoint.copy(point).applyQuaternion(inverseZRotation));
    }

    if (bounds.isEmpty()) return null;

    const fittedCenter = bounds.getCenter(new THREE.Vector3()).applyQuaternion(zRotation);
    const size = bounds.getSize(new THREE.Vector3());
    return [fittedCenter.x, fittedCenter.y, fittedCenter.z, 0, 0, rotationZ,
        size.x, size.y, size.z, 0, 0, 0, 0, 0, 0, 0];
}
