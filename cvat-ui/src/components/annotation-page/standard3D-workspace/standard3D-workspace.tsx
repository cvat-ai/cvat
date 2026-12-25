// Copyright (C) 2021-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useCallback, useRef } from 'react';
import { useSelector } from 'react-redux';
import Layout from 'antd/lib/layout';

import {
    DimensionType, Issue, ObjectState, ShapeType,
} from 'cvat-core-wrapper';
import { Canvas3d } from 'cvat-canvas3d-wrapper';
import { CombinedState } from 'reducers';
import ControlsSideBarContainer from 'containers/annotation-page/standard3D-workspace/controls-side-bar/controls-side-bar';
import ObjectSideBarComponent from 'components/annotation-page/standard-workspace/objects-side-bar/objects-side-bar';
import ObjectsListContainer from 'containers/annotation-page/standard-workspace/objects-side-bar/objects-list';
import CanvasContextMenuContainer from 'containers/annotation-page/canvas/canvas-context-menu';
import CanvasLayout, { type CanvasLayoutHandle } from 'components/annotation-page/canvas/grid-layout/canvas-layout';
import CanvasPointContextMenuComponent from 'components/annotation-page/canvas/views/canvas2d/canvas-point-context-menu';
import RemoveConfirmComponent from 'components/annotation-page/standard-workspace/remove-confirm';
import PropagateConfirmComponent from 'components/annotation-page/standard-workspace/propagate-confirm';
import Review3D from 'components/annotation-page/review/review3d';
import { focusObject } from 'utils/annotation';

export default function StandardWorkspace3DComponent(): JSX.Element {
    const canvas = useSelector((state: CombinedState) => state.annotation.canvas.instance);
    const layoutRef = useRef<CanvasLayoutHandle>(null);
    const onFocusObject = useCallback((objectState: ObjectState): void => {
        if (canvas instanceof Canvas3d && objectState.shapeType === ShapeType.CUBOID) {
            layoutRef.current?.revealMainView();
        }
        focusObject(objectState, canvas);
    }, [canvas]);
    const revealMainView = useCallback(() => layoutRef.current?.revealMainView(), []);
    const focusIssue = useCallback((issue: Issue): void => {
        if (canvas instanceof Canvas3d && issue.position) canvas.focusPosition(issue.position);
    }, [canvas]);

    return (
        <Layout hasSider className='cvat-standard-workspace'>
            <ControlsSideBarContainer />
            <CanvasLayout type={DimensionType.DIMENSION_3D} layoutRef={layoutRef} />
            <ObjectSideBarComponent
                objectsList={<ObjectsListContainer onFocusObject={onFocusObject} />}
                onFocusIssue={focusIssue}
            />
            <Review3D revealMainView={revealMainView} />
            <PropagateConfirmComponent />
            <CanvasContextMenuContainer />
            <CanvasPointContextMenuComponent />
            <RemoveConfirmComponent />
        </Layout>
    );
}
