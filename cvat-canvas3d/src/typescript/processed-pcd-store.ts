// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import * as THREE from 'three';

import type { PointCloudPoints } from './utils';

const PROCESSED_PCD_VERSION = 1;

interface StoredAttribute {
    array: Float32Array;
    itemSize: number;
    normalized: boolean;
}

export interface StoredGeometry {
    version: number;
    attributes: Record<string, StoredAttribute>;
    sphere: { center: [number, number, number]; radius: number };
    box: { min: [number, number, number]; max: [number, number, number] };
}

export function deserializeGeometry(stored: StoredGeometry): PointCloudPoints | null {
    if (stored.version !== PROCESSED_PCD_VERSION) {
        return null;
    }

    const geometry = new THREE.BufferGeometry();
    for (const [name, attribute] of Object.entries(stored.attributes)) {
        geometry.setAttribute(name, new THREE.BufferAttribute(
            attribute.array, attribute.itemSize, attribute.normalized,
        ));
    }
    geometry.boundingSphere = new THREE.Sphere(new THREE.Vector3(...stored.sphere.center), stored.sphere.radius);
    geometry.boundingBox = new THREE.Box3(
        new THREE.Vector3(...stored.box.min), new THREE.Vector3(...stored.box.max),
    );
    return new THREE.Points(geometry, new THREE.PointsMaterial({ size: 0.005, vertexColors: true }));
}

export function serializeGeometry(points: PointCloudPoints): StoredGeometry | null {
    const { geometry } = points;
    if (!geometry.boundingSphere || !geometry.boundingBox) return null;

    const attributes: Record<string, StoredAttribute> = {};
    for (const [name, attribute] of Object.entries(geometry.attributes)) {
        if (!(attribute instanceof THREE.BufferAttribute) || !(attribute.array instanceof Float32Array)) return null;
        attributes[name] = {
            array: attribute.array,
            itemSize: attribute.itemSize,
            normalized: attribute.normalized,
        };
    }
    const { boundingSphere, boundingBox } = geometry;
    return {
        version: PROCESSED_PCD_VERSION,
        attributes,
        sphere: { center: boundingSphere.center.toArray(), radius: boundingSphere.radius },
        box: { min: boundingBox.min.toArray(), max: boundingBox.max.toArray() },
    };
}
