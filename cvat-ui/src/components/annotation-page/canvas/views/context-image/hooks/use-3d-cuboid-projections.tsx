// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useCallback, useMemo } from 'react';
import { useDispatch, useSelector } from 'react-redux';

import { activateObject, collapseObjectItems } from 'actions/annotation-actions';
import { Canvas3d } from 'cvat-canvas3d-wrapper';
import { ObjectState, ShapeType } from 'cvat-core-wrapper';
import { getObjectStateColor } from 'components/annotation-page/standard-workspace/objects-side-bar/shared';
import { ActiveControl, CombinedState } from 'reducers';
import getHiddenZLayers from 'utils/get-hidden-z-layers';
import { shallowEqual, ThunkDispatch } from 'utils/redux';
import { getRelatedImageMetadata } from 'utils/related-image-calibrations';
import { focusObject } from 'utils/annotation';
import type { Size } from 'utils/geometry';
import CuboidProjection from '../cuboid-projection';
import { SVGObjectType } from '../context-image-svg-overlay';
import type { SVGObject } from '../context-image-svg-overlay';

interface Params {
    contextImageName: string | undefined;
    imageSize: Size;
    onObjectFocused?(): void;
}

interface CuboidProjectionInteraction {
    objects: SVGObject[];
    onObjectClick(object: SVGObject, event: React.MouseEvent<SVGGElement>): void;
    onObjectMouseEnter(object: SVGObject): void;
    onObjectDoubleClick(object: SVGObject, event: React.MouseEvent<SVGGElement>): void;
}

export default function useCuboidProjections({
    contextImageName,
    imageSize,
    onObjectFocused,
}: Params): CuboidProjectionInteraction {
    const dispatch = useDispatch<ThunkDispatch>();
    const {
        annotations,
        canvas,
        calibration,
        isCursorActive,
        activatedStateID,
        colorBy,
        opacity,
        selectedOpacity,
        outlined,
        outlineColor,
        hiddenZLayers,
    } = useSelector((state: CombinedState) => {
        const calibratedRelatedImagesMetadata = state.annotation.player.frame.data?.calibratedRelatedImagesMetadata;
        const { shapes } = state.settings;

        return {
            annotations: state.annotation.annotations.states as ObjectState[],
            canvas: state.annotation.canvas.instance as Canvas3d | null,
            isCursorActive: state.annotation.canvas.activeControl === ActiveControl.CURSOR,
            activatedStateID: state.annotation.annotations.activatedStateID,
            colorBy: shapes.colorBy,
            opacity: shapes.opacity / 100,
            selectedOpacity: shapes.selectedOpacity / 100,
            outlined: shapes.outlined,
            outlineColor: shapes.outlineColor,
            hiddenZLayers: getHiddenZLayers(state),
            calibration: contextImageName && calibratedRelatedImagesMetadata?.length ?
                getRelatedImageMetadata(calibratedRelatedImagesMetadata, contextImageName) :
                null,
        };
    }, shallowEqual);

    const objects = useMemo<SVGObject[]>(() => {
        if (!calibration) {
            return [];
        }

        return annotations.reduce<SVGObject[]>((projectionObjects, annotation) => {
            if (
                annotation.shapeType !== ShapeType.CUBOID ||
                !annotation.points ||
                annotation.hidden ||
                hiddenZLayers.has(annotation.zOrder) ||
                annotation.outside
            ) {
                return projectionObjects;
            }

            const isActive = annotation.clientID === activatedStateID;
            const color = getObjectStateColor(annotation, colorBy).hex;
            projectionObjects.push({
                id: `cuboid-projection:${annotation.clientID}`,
                type: SVGObjectType.CUBOID_PROJECTION,
                state: annotation,
                className: 'cvat-context-image-cuboid-projection',
                render: (scale): JSX.Element => (
                    <CuboidProjection
                        calibration={calibration}
                        cuboidPoints={annotation.points!}
                        color={color}
                        opacity={isActive ? selectedOpacity : opacity}
                        outlined={outlined}
                        outlineColor={outlineColor}
                        occluded={annotation.occluded}
                        isGroundTruth={annotation.isGroundTruth}
                        scale={scale}
                        imageSize={imageSize}
                    />
                ),
            });

            return projectionObjects;
        }, []);
    }, [
        activatedStateID,
        annotations,
        calibration,
        colorBy,
        hiddenZLayers,
        opacity,
        outlineColor,
        outlined,
        imageSize,
        selectedOpacity,
    ]);

    const onObjectClick = useCallback((object: SVGObject, event: React.MouseEvent<SVGGElement>): void => {
        if (object.type !== SVGObjectType.CUBOID_PROJECTION || !isCursorActive) {
            return;
        }

        event.stopPropagation();
    }, [isCursorActive]);
    const onObjectMouseEnter = useCallback((object: SVGObject): void => {
        if (
            object.type !== SVGObjectType.CUBOID_PROJECTION ||
            !object.state ||
            object.state.clientID === null ||
            object.state.clientID === activatedStateID
        ) {
            return;
        }

        dispatch(activateObject(object.state.clientID, null, null));
    }, [activatedStateID, dispatch]);
    const onObjectDoubleClick = useCallback((object: SVGObject, event: React.MouseEvent<SVGGElement>): void => {
        if (
            object.type !== SVGObjectType.CUBOID_PROJECTION ||
            !object.state ||
            object.state.clientID === null ||
            !canvas
        ) {
            return;
        }

        event.stopPropagation();
        focusObject(object.state, canvas);
        dispatch(collapseObjectItems([object.state], false));
        onObjectFocused?.();
    }, [canvas, dispatch, onObjectFocused]);

    return {
        objects,
        onObjectClick,
        onObjectMouseEnter,
        onObjectDoubleClick,
    };
}
