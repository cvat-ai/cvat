// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useMemo } from 'react';
import { projectCuboid } from 'cvat-canvas3d-wrapper';
import type { CameraCalibration } from 'cvat-canvas3d-wrapper';

interface CuboidProjectionProps {
    calibration: CameraCalibration;
    cuboidPoints: number[];
    color: string;
    opacity: number;
    outlined: boolean;
    outlineColor: string;
    occluded: boolean;
    scale: number;
}

const CuboidProjection = React.memo(({
    calibration,
    cuboidPoints,
    color,
    opacity,
    outlined,
    outlineColor,
    occluded,
    scale,
}: CuboidProjectionProps): JSX.Element | null => {
    const [x, y, z, rotationX, rotationY, rotationZ, width, height, depth] = cuboidPoints;
    const projection = useMemo(
        () => projectCuboid(
            calibration,
            [x, y, z, rotationX, rotationY, rotationZ, width, height, depth],
        ),
        [calibration, x, y, z, rotationX, rotationY, rotationZ, width, height, depth],
    );

    if (!projection) {
        return null;
    }

    return (
        <g
            fill={color}
            fillOpacity={opacity}
            stroke={outlined ? outlineColor || 'black' : color}
            strokeDasharray={occluded ? `${4 / scale} ${4 / scale}` : undefined}
            strokeWidth={1 / scale}
        >
            {projection.faces.map((face, index) => (
                <polygon
                    key={`face-${index}`}
                    points={face.map((point) => point.join(',')).join(' ')}
                    stroke='none'
                />
            ))}
            {projection.edges.map(([from, to], index) => (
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
