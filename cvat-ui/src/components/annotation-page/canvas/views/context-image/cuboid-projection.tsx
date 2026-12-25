// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useMemo } from 'react';
import { projectCuboid } from 'cvat-canvas3d-wrapper';
import type { CameraCalibration, ProjectedPoint } from 'cvat-canvas3d-wrapper';
import type { Size } from 'utils/geometry';

interface CuboidProjectionProps {
    calibration: CameraCalibration;
    cuboidPoints: number[];
    color: string;
    fill?: string;
    opacity: number;
    outlined: boolean;
    outlineColor: string;
    occluded: boolean;
    isGroundTruth?: boolean;
    scale: number;
    imageSize: Size;
}

function boundaryDistance(
    point: ProjectedPoint,
    axis: 0 | 1,
    // Pixel coordinate of the boundary on the selected axis.
    boundary: number,
): number {
    // Axis 0 is x and 1 is y. The zero boundary is a minimum side;
    // other boundaries are maximum sides.
    return boundary === 0 ? point[axis] : boundary - point[axis];
}

function findBoundaryIntersection(
    [fromX, fromY]: ProjectedPoint,
    [toX, toY]: ProjectedPoint,
    fromDistance: number,
    toDistance: number,
): ProjectedPoint {
    const ratio = fromDistance / (fromDistance - toDistance);
    return [fromX + ratio * (toX - fromX), fromY + ratio * (toY - fromY)];
}

function clipPolygonAtBoundary(
    polygon: ProjectedPoint[],
    axis: 0 | 1,
    boundary: number,
): ProjectedPoint[] {
    if (!polygon.length) {
        return polygon;
    }

    const clippedPoints: ProjectedPoint[] = [];
    let previousPoint = polygon[polygon.length - 1];
    let previousDistance = boundaryDistance(previousPoint, axis, boundary);
    let previousInside = previousDistance >= 0;

    for (const currentPoint of polygon) {
        const currentDistance = boundaryDistance(currentPoint, axis, boundary);
        const currentInside = currentDistance >= 0;
        if (currentInside !== previousInside) {
            clippedPoints.push(findBoundaryIntersection(
                previousPoint,
                currentPoint,
                previousDistance,
                currentDistance,
            ));
        }

        if (currentInside) {
            clippedPoints.push(currentPoint);
        }

        previousPoint = currentPoint;
        previousDistance = currentDistance;
        previousInside = currentInside;
    }

    return clippedPoints;
}

function clipLineAtBoundary(
    [from, to]: [ProjectedPoint, ProjectedPoint],
    axis: 0 | 1,
    boundary: number,
): [ProjectedPoint, ProjectedPoint] | null {
    const fromDistance = boundaryDistance(from, axis, boundary);
    const toDistance = boundaryDistance(to, axis, boundary);
    const fromInside = fromDistance >= 0;
    const toInside = toDistance >= 0;

    if (!fromInside && !toInside) {
        return null;
    }

    if (fromInside === toInside) {
        return [from, to];
    }

    const intersection = findBoundaryIntersection(from, to, fromDistance, toDistance);
    return fromInside ? [from, intersection] : [intersection, to];
}

function clipPolygon(polygon: ProjectedPoint[], { width, height }: Size): ProjectedPoint[] {
    const leftClipped = clipPolygonAtBoundary(polygon, 0, 0);
    const rightClipped = clipPolygonAtBoundary(leftClipped, 0, width);
    const topClipped = clipPolygonAtBoundary(rightClipped, 1, 0);
    return clipPolygonAtBoundary(topClipped, 1, height);
}

function clipLine(
    line: [ProjectedPoint, ProjectedPoint],
    { width, height }: Size,
): [ProjectedPoint, ProjectedPoint] | null {
    const leftClipped = clipLineAtBoundary(line, 0, 0);
    if (!leftClipped) {
        return null;
    }

    const rightClipped = clipLineAtBoundary(leftClipped, 0, width);
    if (!rightClipped) {
        return null;
    }

    const topClipped = clipLineAtBoundary(rightClipped, 1, 0);
    if (!topClipped) {
        return null;
    }

    return clipLineAtBoundary(topClipped, 1, height);
}

const CuboidProjection = React.memo(({
    calibration,
    cuboidPoints,
    color,
    fill = color,
    opacity,
    outlined,
    outlineColor,
    occluded,
    isGroundTruth = false,
    scale,
    imageSize,
}: CuboidProjectionProps): JSX.Element | null => {
    const [x, y, z, rotationX, rotationY, rotationZ, width, height, depth] = cuboidPoints;
    const projection = useMemo(
        () => projectCuboid(
            calibration,
            [x, y, z, rotationX, rotationY, rotationZ, width, height, depth],
        ),
        [calibration, x, y, z, rotationX, rotationY, rotationZ, width, height, depth],
    );
    const boundedProjection = useMemo(
        () => projection && {
            faces: projection.faces
                .map((face) => clipPolygon(face, imageSize))
                .filter((face) => face.length >= 3),
            edges: projection.edges
                .map((edge) => clipLine(edge, imageSize))
                .filter((edge): edge is [ProjectedPoint, ProjectedPoint] => edge !== null),
        },
        [imageSize.height, imageSize.width, projection],
    );

    if (!boundedProjection) {
        return null;
    }

    return (
        <g
            className={isGroundTruth ? 'cvat_canvas_ground_truth' : undefined}
            fill={fill}
            fillOpacity={opacity}
            stroke={outlined && !isGroundTruth ? outlineColor || 'black' : color}
            strokeDasharray={occluded && !isGroundTruth ? `${4 / scale} ${4 / scale}` : undefined}
            strokeWidth={(isGroundTruth ? 1.25 : 1) / scale}
        >
            {boundedProjection.faces.map((face, index) => (
                <polygon
                    key={`face-${index}`}
                    points={face.map((point) => point.join(',')).join(' ')}
                    stroke='none'
                />
            ))}
            {boundedProjection.edges.map(([from, to], index) => (
                <line
                    key={`edge-${index}`}
                    x1={from[0]}
                    x2={to[0]}
                    y1={from[1]}
                    y2={to[1]}
                />
            ))}
        </g>
    );
});

export default CuboidProjection;
