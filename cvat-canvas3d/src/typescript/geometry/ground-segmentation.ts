// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import * as THREE from 'three';
import { cuboidCorners } from '../cuboid';

const AREA_MARGIN = 1;
const TILE_SIZE = 0.15;
const SURFACE_FIT_TOLERANCE = 0.12;
const FOOTPRINT_GROUND_THRESHOLD = 0.05;
const OUTSIDE_GROUND_THRESHOLD = 0.15;
const MAX_GROUND_SLOPE = 0.5;
const SEED_PERCENTILE = 0.1;
const MIN_GROUND_CELLS = 3;
const MIN_PLANE_SPREAD = TILE_SIZE / 2;
const COORDINATE_ROUNDING_TOLERANCE = 32 * Number.EPSILON;

interface GroundPlane {
    x: number;
    y: number;
    height: number;
    slopeX: number;
    slopeY: number;
}

interface GroundTile {
    minX: number;
    minY: number;
    width: number;
    height: number;
    plane: GroundPlane;
    children: GroundTile[];
}

interface Footprint {
    minX: number;
    maxX: number;
    minY: number;
    maxY: number;
}

function groundHeight(plane: GroundPlane, x: number, y: number): number {
    return plane.height + plane.slopeX * (x - plane.x) + plane.slopeY * (y - plane.y);
}

function fitPlane(points: THREE.Vector3[]): GroundPlane | null {
    if (points.length < MIN_GROUND_CELLS) return null;

    // Fit z = mean.z + slopeX * (x - mean.x) + slopeY * (y - mean.y) by least squares.
    const mean = points.reduce((sum, point) => sum.add(point), new THREE.Vector3()).divideScalar(points.length);
    let xx = 0;
    let xy = 0;
    let yy = 0;
    let xz = 0;
    let yz = 0;
    for (const point of points) {
        const dx = point.x - mean.x;
        const dy = point.y - mean.y;
        const dz = point.z - mean.z;
        xx += dx * dx;
        xy += dx * dy;
        yy += dy * dy;
        xz += dx * dz;
        yz += dy * dz;
    }

    // Closely clustered or nearly collinear points cannot reliably determine both slopes.
    const determinant = xx * yy - xy * xy;
    if (xx < points.length * MIN_PLANE_SPREAD ** 2 || yy < points.length * MIN_PLANE_SPREAD ** 2 ||
        determinant <= xx * yy * 0.01) return null;

    const slopeX = (xz * yy - yz * xy) / determinant;
    const slopeY = (yz * xx - xz * xy) / determinant;
    // Reject slopes too steep for the ground model.
    if (Math.hypot(slopeX, slopeY) > MAX_GROUND_SLOPE) return null;

    return {
        x: mean.x, y: mean.y, height: mean.z, slopeX, slopeY,
    };
}

/**
 * Returns the index of the child tile that contains the point,
 * assuming the tile is split in four quadrants.
 */
function childTileIndex(point: THREE.Vector3, centerX: number, centerY: number): number {
    return (point.x >= centerX ? 1 : 0) + (point.y >= centerY ? 2 : 0);
}

/**
 * Refines the tile's plane and populates the children tiles.
 */
function buildTileHierarchy(
    points: THREE.Vector3[], tile: GroundTile, depth: number,
): GroundTile {
    // normally, parent plane is passed to children. here we try to refine the plane for this
    // finer tile specifically and fallback to the parent plane if the refinement is not possible
    const compatiblePoints = points.filter((point) => (
        Math.abs(point.z - groundHeight(tile.plane, point.x, point.y)) <= SURFACE_FIT_TOLERANCE
    ));
    const refinedPlane = fitPlane(compatiblePoints) ?? tile.plane;
    const centerX = tile.minX + tile.width / 2;
    const centerY = tile.minY + tile.height / 2;
    const refinedTile: GroundTile = { ...tile, plane: refinedPlane };
    if (depth === 0 || !points.length) return refinedTile;

    // split tile in four quadrants and assign points to each quadrant
    const groups: THREE.Vector3[][] = [[], [], [], []];
    for (const point of points) {
        const index = childTileIndex(point, centerX, centerY);
        groups[index].push(point);
    }
    refinedTile.children = groups.map((group, index) => buildTileHierarchy(group, {
        minX: refinedTile.minX + (index % 2) * (refinedTile.width / 2),
        minY: refinedTile.minY + Math.floor(index / 2) * (refinedTile.height / 2),
        width: refinedTile.width / 2,
        height: refinedTile.height / 2,
        plane: refinedPlane,
        children: [],
    }, depth - 1));

    return refinedTile;
}

function cellIndex(coordinate: number, minimum: number, scale: number, divisions: number): number {
    return Math.min(divisions - 1, Math.floor((coordinate - minimum) * scale));
}

/**
 * Estimate the ground surface and provide tile lookup.
 */
function segmentGround(
    points: readonly THREE.Vector3[], withMarginBoundingBox: THREE.Box3,
): (point: THREE.Vector3) => GroundTile | null {
    const width = withMarginBoundingBox.max.x - withMarginBoundingBox.min.x;
    const height = withMarginBoundingBox.max.y - withMarginBoundingBox.min.y;
    // how many times the area must be split in half to achieve a tile size of TILE_SIZE or smaller
    const depth = Math.max(0, Math.ceil(Math.log2(Math.max(width, height) / TILE_SIZE)));
    const divisions = 2 ** depth;
    const xScale = divisions / width;
    const yScale = divisions / height;
    const cellsLowest = new Map<string, THREE.Vector3>();
    for (const point of points) {
        const x = cellIndex(point.x, withMarginBoundingBox.min.x, xScale, divisions);
        const y = cellIndex(point.y, withMarginBoundingBox.min.y, yScale, divisions);
        const key = `${x},${y}`;
        const lowestPoint = cellsLowest.get(key);
        if (!lowestPoint || point.z < lowestPoint.z) {
            cellsLowest.set(key, point);
        }
    }

    const lowestPoints = [...cellsLowest.values()];
    const heights = lowestPoints.map((point) => point.z).sort((a, b) => a - b);
    // take seed height from a low percentile to avoid low outliers influence
    const seedHeight = heights.length ? heights[Math.floor((heights.length - 1) * SEED_PERCENTILE)] : null;
    const seeds = seedHeight === null ? [] : lowestPoints.filter((point) => (
        Math.abs(point.z - seedHeight) <= SURFACE_FIT_TOLERANCE
    ));
    // the coarsest initial tile that covers the entire area, with a plane fitted to the seed points
    const initialTile: GroundTile | null = seeds.length < MIN_GROUND_CELLS ? null : {
        minX: withMarginBoundingBox.min.x,
        minY: withMarginBoundingBox.min.y,
        width,
        height,
        plane: fitPlane(seeds) ?? {
            x: 0, y: 0, height: seedHeight, slopeX: 0, slopeY: 0,
        },
        children: [],
    };
    const rootTile = initialTile ? buildTileHierarchy(lowestPoints, initialTile, depth) : null;

    return (point: THREE.Vector3): GroundTile | null => {
        if (!rootTile) return null;

        // look at the most fine tile available for this point
        let tile = rootTile;
        while (tile.children.length) {
            const index = childTileIndex(point, tile.minX + tile.width / 2, tile.minY + tile.height / 2);
            tile = tile.children[index];
        }

        return tile;
    };
}

function buildFootprint(
    points: readonly THREE.Vector3[], groundAt: (point: THREE.Vector3) => GroundTile | null,
): Footprint | null {
    let footprint: Footprint | null = null;
    for (const point of points) {
        const tile = groundAt(point);
        if (tile && point.z - groundHeight(tile.plane, point.x, point.y) > OUTSIDE_GROUND_THRESHOLD) {
            if (!footprint) {
                footprint = {
                    minX: point.x, maxX: point.x, minY: point.y, maxY: point.y,
                };
            } else {
                footprint.minX = Math.min(footprint.minX, point.x);
                footprint.maxX = Math.max(footprint.maxX, point.x);
                footprint.minY = Math.min(footprint.minY, point.y);
                footprint.maxY = Math.max(footprint.maxY, point.y);
            }
        }
    }
    return footprint;
}

function isInsideFootprint(point: THREE.Vector3, footprint: Footprint | null): boolean {
    return !!footprint && point.x >= footprint.minX && point.x <= footprint.maxX &&
        point.y >= footprint.minY && point.y <= footprint.maxY;
}

/**
 * Select finite cloud points inside the cuboid, excluding points classified as ground.
 *
 * @param cloud - Point cloud in the same coordinate system as the cuboid.
 * @param cuboid - Cuboid with center, XYZ rotation, and dimensions in its first nine values.
 * @returns Points inside the cuboid that are not classified as ground.
 */
export function selectNonGroundPointsInCuboid(cloud: THREE.Points, cuboid: number[]): THREE.Vector3[] {
    const cuboidBoundingBox = new THREE.Box3().setFromPoints(cuboidCorners(cuboid));
    const withMarginBoundingBox = cuboidBoundingBox.clone().expandByScalar(AREA_MARGIN);
    const positions = cloud.geometry.getAttribute('position');
    const withinMarginPoints: THREE.Vector3[] = [];
    const point = new THREE.Vector3();

    for (let index = 0; index < positions.count; index++) {
        point.fromBufferAttribute(positions, index);
        if (Number.isFinite(point.x) && Number.isFinite(point.y) && Number.isFinite(point.z) &&
            withMarginBoundingBox.containsPoint(point)) {
            withinMarginPoints.push(point.clone());
        }
    }

    const groundAt = segmentGround(withinMarginPoints, withMarginBoundingBox);
    const [x, y, z, rotationX, rotationY, rotationZ, width, height, depth] = cuboid;
    const center = new THREE.Vector3(x, y, z);
    // Fitting and rotating back can place boundary points just outside due to floating-point rounding.
    const boundaryTolerance = COORDINATE_ROUNDING_TOLERANCE * Math.max(
        1, Math.abs(x), Math.abs(y), Math.abs(z), Math.abs(width), Math.abs(height), Math.abs(depth),
    );
    const inverseRotation = new THREE.Quaternion().setFromEuler(
        new THREE.Euler(rotationX, rotationY, rotationZ),
    ).invert();

    const cuboidPoints = withinMarginPoints.filter((candidatePoint) => {
        // point in local upright cuboid coordinates with it's center at the origin
        const localPoint = candidatePoint.clone().sub(center).applyQuaternion(inverseRotation);

        return Math.abs(localPoint.x) <= width / 2 + boundaryTolerance &&
            Math.abs(localPoint.y) <= height / 2 + boundaryTolerance &&
            Math.abs(localPoint.z) <= depth / 2 + boundaryTolerance;
    });
    const footprint = buildFootprint(cuboidPoints, groundAt);
    const selectedPoints = cuboidPoints.filter((candidatePoint) => {
        const tile = groundAt(candidatePoint);
        if (!tile) return true;

        const threshold = isInsideFootprint(candidatePoint, footprint) ?
            FOOTPRINT_GROUND_THRESHOLD : OUTSIDE_GROUND_THRESHOLD;
        return Math.abs(candidatePoint.z - groundHeight(tile.plane, candidatePoint.x, candidatePoint.y)) > threshold;
    });

    return selectedPoints;
}
