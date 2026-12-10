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
    render(scale: number): React.ReactNode;
    onDoubleClick?(): void;
};

interface Props {
    imageSize: Size;
    scale: number;
    objects: SVGObject[];
    className?: string;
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
        >
            <rect
                className='cvat-context-image-svg-overlay-hit-area'
                width={imageWidth}
                height={imageHeight}
            />
            {objects.map((object) => {
                const isIssue = object.type === SVGObjectType.ISSUE_PROJECTION;
                const passive = isIssue && !object.onDoubleClick;
                const handleDoubleClick = (event: React.MouseEvent<SVGGElement>): void => {
                    if (object.onDoubleClick) {
                        event.stopPropagation();
                        object.onDoubleClick();
                    } else {
                        onObjectDoubleClick(object, event);
                    }
                };
                return (
                    <g
                        key={object.id}
                        className={object.className}
                        pointerEvents={passive ? 'none' : undefined}
                        aria-hidden={isIssue || undefined}
                        onClick={isIssue ? undefined : (event) => onObjectClick(object, event)}
                        onMouseEnter={isIssue ? undefined : () => onObjectMouseEnter(object)}
                        onDoubleClick={passive ? undefined : handleDoubleClick}
                    >
                        {object.render(scale)}
                    </g>
                );
            })}
        </svg>
    );
}

export default React.memo(ContextImageSVGOverlay);
