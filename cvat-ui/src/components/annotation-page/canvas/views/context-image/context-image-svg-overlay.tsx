// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useCallback } from 'react';
import classNames from 'classnames';

import type { ObjectState } from 'cvat-core-wrapper';
import type { Size } from 'utils/geometry';

export enum SVGObjectType {
    CAMERA_RAY = 'camera-ray',
    CUBOID_PROJECTION = 'cuboid-projection',
    ISSUE_PROJECTION = 'issue-projection',
}

export type SVGObject = {
    id: string;
    type: SVGObjectType;
    state?: ObjectState;
    className?: string;
    passive?: boolean;
    render(scale: number): React.ReactNode;
};

interface Props {
    imageSize: Size;
    scale: number;
    objects: SVGObject[];
    className?: string;
    onDoubleClickCapture?: React.MouseEventHandler<SVGSVGElement>;
    onBackgroundClick(point: [number, number], event: React.MouseEvent<SVGSVGElement>): void;
    onObjectClick(object: SVGObject, event: React.MouseEvent<SVGGElement>): void;
    onObjectMouseEnter(object: SVGObject): void;
    onObjectDoubleClick(object: SVGObject, event: React.MouseEvent<SVGGElement>): void;
}

function ContextImageSVGOverlay(props: Props): JSX.Element {
    const {
        imageSize,
        scale,
        objects,
        className,
        onDoubleClickCapture,
        onBackgroundClick,
        onObjectClick,
        onObjectMouseEnter,
        onObjectDoubleClick,
    } = props;

    const onOverlayClick = useCallback((event: React.MouseEvent<SVGSVGElement>): void => {
        const { currentTarget, clientX, clientY } = event;
        const rect = currentTarget.getBoundingClientRect();
        onBackgroundClick([
            (clientX - rect.left) / scale,
            (clientY - rect.top) / scale,
        ], event);
    }, [onBackgroundClick, scale]);

    const { width: imageWidth, height: imageHeight } = imageSize;

    return (
        <svg
            className={classNames('cvat-context-image-svg-overlay', className)}
            viewBox={`0 0 ${imageWidth} ${imageHeight}`}
            onClick={onOverlayClick}
            onDoubleClickCapture={onDoubleClickCapture}
        >
            <rect
                className='cvat-context-image-svg-overlay-hit-area'
                width={imageWidth}
                height={imageHeight}
            />
            {objects.map((object) => {
                const { passive } = object;
                return (
                    <g
                        key={object.id}
                        className={object.className}
                        pointerEvents={passive ? 'none' : undefined}
                        aria-hidden={passive || undefined}
                        onClick={passive ? undefined : (event) => onObjectClick(object, event)}
                        onMouseEnter={passive ? undefined : () => onObjectMouseEnter(object)}
                        onDoubleClick={passive ? undefined : (event) => onObjectDoubleClick(object, event)}
                    >
                        {object.render(scale)}
                    </g>
                );
            })}
        </svg>
    );
}

export default React.memo(ContextImageSVGOverlay);
