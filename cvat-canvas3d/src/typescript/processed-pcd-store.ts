// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import * as THREE from 'three';
import type { KeyValueStorage } from 'cvat-core/src/key-value-storage';

const PROCESSED_PCD_VERSION = 1;

interface StoreIdentity {
    frame: number;
    sourceVersion: string;
}

interface StoredAttribute {
    array: Float32Array;
    itemSize: number;
    normalized: boolean;
}

export interface StoredGeometry {
    id: string;
    attributes: Record<string, StoredAttribute>;
    sphere: { center: [number, number, number]; radius: number };
    box: { min: [number, number, number]; max: [number, number, number] };
}

function keyFor(identity: StoreIdentity): string {
    return `${identity.frame}_${identity.sourceVersion}_${PROCESSED_PCD_VERSION}`;
}

export async function getProcessedPCD(
    storage: KeyValueStorage<StoredGeometry> | null, identity: StoreIdentity,
): Promise<THREE.Points | null> {
    if (!storage || !identity.sourceVersion) return null;

    try {
        const stored = await storage.get(keyFor(identity));
        if (!stored) return null;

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
    } catch (error) {
        console.warn('Could not read processed PCD from storage', error);
        return null;
    }
}

export async function storeProcessedPCD(
    storage: KeyValueStorage<StoredGeometry> | null, identity: StoreIdentity, geometry: THREE.BufferGeometry,
): Promise<void> {
    if (!storage || !identity.sourceVersion || !geometry.boundingSphere || !geometry.boundingBox) return;

    try {
        const id = keyFor(identity);
        const attributes: Record<string, StoredAttribute> = {};
        for (const [name, attribute] of Object.entries(geometry.attributes)) {
            if (!(attribute instanceof THREE.BufferAttribute) || !(attribute.array instanceof Float32Array)) return;
            attributes[name] = {
                array: attribute.array,
                itemSize: attribute.itemSize,
                normalized: attribute.normalized,
            };
        }
        const { boundingSphere, boundingBox } = geometry;
        const entry: StoredGeometry = {
            id,
            attributes,
            sphere: { center: boundingSphere.center.toArray(), radius: boundingSphere.radius },
            box: { min: boundingBox.min.toArray(), max: boundingBox.max.toArray() },
        };
        await storage.set(id, entry);
    } catch (error) {
        console.warn('Could not write processed PCD to storage', error);
    }
}
