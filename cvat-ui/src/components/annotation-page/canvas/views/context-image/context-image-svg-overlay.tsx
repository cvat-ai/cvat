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

    const onOverlayDoubleClick = useCallback((event: React.MouseEvent<SVGSVGElement>): void => {
        const { currentTarget, clientX, clientY } = event;
        const screenPoint = new DOMPoint(clientX, clientY);
        // Check the topmost issue projection first while leaving pointer input to the image and annotations.
        const projection = Array.from(currentTarget.querySelectorAll<SVGGElement>('[data-issue-focus-id]'))
            .reverse().find((group) => Array.from(group.querySelectorAll<SVGGeometryElement>('polygon, line'))
                .some((shape) => {
                    const matrix = shape.getScreenCTM();
                    if (!matrix) return false;
                    const point = screenPoint.matrixTransform(matrix.inverse());
                    return shape.tagName === 'polygon' ? shape.isPointInFill(point) : shape.isPointInStroke(point);
                }));
        const focusIssue = objects.find(({ id }) => id === projection?.dataset.issueFocusId)?.onDoubleClick;
        if (focusIssue) {
            event.stopPropagation();
            focusIssue();
        }
    }, [objects]);

    const { width: imageWidth, height: imageHeight } = imageSize;

    return (
        <svg
            className={classNames('cvat-context-image-svg-overlay', className)}
            viewBox={`0 0 ${imageWidth} ${imageHeight}`}
            onClick={onOverlayClick}
            onDoubleClickCapture={onOverlayDoubleClick}
        >
            <rect
                className='cvat-context-image-svg-overlay-hit-area'
                width={imageWidth}
                height={imageHeight}
            />
            {objects.map((object) => {
                const passive = object.type === SVGObjectType.ISSUE_PROJECTION;
                return (
                    <g
                        key={object.id}
                        className={object.className}
                        data-issue-focus-id={object.onDoubleClick ? object.id : undefined}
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
