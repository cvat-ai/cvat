// Copyright (C) 2020-2022 Intel Corporation
//
// SPDX-License-Identifier: MIT

import {
    Canvas,
    CanvasMode,
    CanvasHistorySource,
    CanvasEditOperation,
    RectDrawingMethod,
    CuboidDrawingMethod,
    finalizePastedShapePoints,
    InteractionData as _InteractionData,
    InteractionResult as _InteractionResult,
    HighlightSeverity as _HighlightSeverity,
    RenderData as _RenderData,
    Image as _Image,
} from 'cvat-canvas/src/typescript/canvas';

export function convertShapesForInteractor(
    shapes: InteractionResult[],
    shapeType: 'points' | 'rectangle',
    type: 'positive' | 'negative',
): number[][] {
    const reducer = (acc: number[][], _: number, index: number, array: number[]): number[][] => {
        if (!(index % 2)) {
            // 0, 2, 4
            acc.push([array[index], array[index + 1]]);
        }
        return acc;
    };

    return shapes
        .filter((shape: InteractionResult): boolean => shape.type === type && shape.shapeType === shapeType)
        .map((shape: InteractionResult): number[] => shape.points)
        .flat()
        .reduce(reducer, []);
}

export type InteractionData = _InteractionData;
export type InteractionResult = _InteractionResult;
export type HighlightSeverity = _HighlightSeverity;
export type RenderData = _RenderData;
export type Image = _Image;

export {
    Canvas,
    CanvasMode,
    CanvasHistorySource,
    CanvasEditOperation,
    RectDrawingMethod,
    CuboidDrawingMethod,
    finalizePastedShapePoints,
};
