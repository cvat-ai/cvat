// Copyright (C) 2021-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import './styles.scss';
import React, { useCallback, useEffect, useRef } from 'react';
import { connect, useDispatch, useSelector } from 'react-redux';
import Icon, {
    ArrowDownOutlined, ArrowLeftOutlined, ArrowRightOutlined, ArrowUpOutlined,
    ZoomInOutlined, ZoomOutOutlined,
} from '@ant-design/icons';
import Button from 'antd/lib/button';
import Spin from 'antd/lib/spin';

import {
    activateObject,
    confirmCanvasReadyAsync,
    createAnnotationsAsync,
    groupAnnotationsAsync,
    mergeAnnotationsAsync,
    resetCanvas,
    splitAnnotationsAsync,
    updateActiveControl as updateActiveControlAction,
    updateAnnotationsAsync,
    updateCanvasContextMenu,
    getDataFailed,
    canvasErrorOccurred,
    collapseObjectItems,
    clearCurrentFrameCameraRays,
} from 'actions/annotation-actions';
import {
    ActiveControl, ColorBy, CombinedState, ContextMenuType,
    Workspace, CameraRayPoint,
} from 'reducers';
import getHiddenZLayers from 'utils/get-hidden-z-layers';
import { shallowEqual } from 'utils/redux';
import {
    cameraRayFromImagePoint,
    OrientationVisibility, CameraAction, Canvas3d, ViewsDOM,
    CameraRayData,
} from 'cvat-canvas3d-wrapper';

import CVATTooltip from 'components/common/cvat-tooltip';
import { CameraRotateRightIcon } from 'icons';
import { EventScope } from 'cvat-logger';
import {
    getCore, ObjectState, ObjectType, Job,
} from 'cvat-core-wrapper';
import GlobalHotKeys from 'utils/mousetrap-react';
import { ShortcutScope } from 'utils/enums';
import { registerComponentShortcuts } from 'actions/shortcuts-actions';
import { subKeyMap } from 'utils/component-subkeymap';
import { scrollAndExpandState } from 'utils/objects-sidebar';
import { getRelatedImageMetadata } from 'utils/related-image-calibrations';

const cvat = getCore();

const componentShortcuts = {
    TILT_UP: {
        name: 'Rotate camera up',
        description: 'Rotate the camera upward around the target',
        sequences: ['shift+up'],
        scope: ShortcutScope['3D_ANNOTATION_WORKSPACE'],
    },
    TILT_DOWN: {
        name: 'Rotate camera down',
        description: 'Rotate the camera downward around the target',
        sequences: ['shift+down'],
        scope: ShortcutScope['3D_ANNOTATION_WORKSPACE'],
    },
    ROTATE_LEFT: {
        name: 'Rotate camera left',
        description: 'Rotate the camera left around the target',
        sequences: ['shift+left'],
        scope: ShortcutScope['3D_ANNOTATION_WORKSPACE'],
    },
    ROTATE_RIGHT: {
        name: 'Rotate camera right',
        description: 'Rotate the camera right around the target',
        sequences: ['shift+right'],
        scope: ShortcutScope['3D_ANNOTATION_WORKSPACE'],
    },
    MOVE_UP: {
        name: 'Camera Move Up',
        description: 'Move the camera up',
        sequences: ['alt+u'],
        scope: ShortcutScope['3D_ANNOTATION_WORKSPACE'],
    },
    MOVE_DOWN: {
        name: 'Camera Move Down',
        description: 'Move the camera down',
        sequences: ['alt+o'],
        scope: ShortcutScope['3D_ANNOTATION_WORKSPACE'],
    },
    MOVE_LEFT: {
        name: 'Camera Move Left',
        description: 'Move the camera left',
        sequences: ['alt+j'],
        scope: ShortcutScope['3D_ANNOTATION_WORKSPACE'],
    },
    MOVE_RIGHT: {
        name: 'Camera Move Right',
        description: 'Move the camera right',
        sequences: ['alt+l'],
        scope: ShortcutScope['3D_ANNOTATION_WORKSPACE'],
    },
    ZOOM_IN: {
        name: 'Camera Zoom In',
        description: 'Performs zoom in',
        sequences: ['alt+i'],
        scope: ShortcutScope['3D_ANNOTATION_WORKSPACE'],
    },
    ZOOM_OUT: {
        name: 'Camera Zoom Out',
        description: 'Performs zoom out',
        sequences: ['alt+k'],
        scope: ShortcutScope['3D_ANNOTATION_WORKSPACE'],
    },
    NEXT_OBJECT: {
        name: 'Next object',
        description: 'Go to the next object and center it on the canvas',
        sequences: ['tab'],
        scope: ShortcutScope.ANNOTATION_PAGE,
    },
    PREVIOUS_OBJECT: {
        name: 'Previous object',
        description: 'Go to the previous object and center it on the canvas',
        sequences: ['shift+tab'],
        scope: ShortcutScope.ANNOTATION_PAGE,
    },
};

registerComponentShortcuts(componentShortcuts);

interface StateToProps {
    canvasReady: boolean;
    initialObject: CombinedState['annotation']['job']['queryParameters']['initialObject'];
    opacity: number;
    selectedOpacity: number;
    outlined: boolean;
    outlineColor: string;
    colorBy: ColorBy;
    orientationVisibility: OrientationVisibility;
    controlPointsSize: number;
    focusedObjectPadding: number;
    frameFetching: boolean;
    canvasInstance: Canvas3d;
    jobInstance: Job;
    frameData: any;
    annotations: ObjectState[];
    hiddenZLayers: Set<number>;
    contextMenuVisibility: boolean;
    activeLabelID: number | null;
    activatedStateID: number | null;
    activeObjectType: ObjectType;
    workspace: Workspace;
    frame: number;
    cameraRayPoints: CameraRayPoint[];
    resetZoom: boolean;
}

interface DispatchToProps {
    onSetupCanvas(): void;
    onResetCanvas(): void;
    onCreateAnnotations(states: ObjectState[]): void;
    onGroupAnnotations(states: ObjectState[]): void;
    onMergeAnnotations(states: ObjectState[]): void;
    onSplitAnnotations(state: ObjectState): void;
    onUpdateAnnotations(states: ObjectState[]): void;
    onActivateObject: (activatedStateID: number | null) => void;
    onExpandObject(objectState: ObjectState): void;
    updateActiveControl: (activeControl: ActiveControl) => void;
    onUpdateContextMenu(visible: boolean, left: number, top: number, type: ContextMenuType, pointID?: number): void;
    onGetDataFailed(error: Error): void;
    onCanvasErrorOccurred(error: Error): void;
}

const EMPTY_CAMERA_RAY_POINTS: CameraRayPoint[] = [];

function mapStateToProps(state: CombinedState): StateToProps {
    const {
        annotation: {
            canvas: {
                ready: canvasReady,
                instance: canvasInstance,
                contextMenu: { visible: contextMenuVisibility },
                cameraRays,
            },
            drawing: { activeLabelID, activeObjectType },
            job: { instance: jobInstance, queryParameters: { initialObject } },
            player: {
                frame: { data: frameData, number: frame, fetching: frameFetching },
            },
            annotations: {
                states: annotations,
                activatedStateID,
            },
            workspace,
        },
        settings: {
            player: {
                resetZoom,
            },
            workspace: {
                controlPointsSize,
                focusedObjectPadding,
            },
            shapes: {
                opacity, colorBy, selectedOpacity, outlined, outlineColor, orientationVisibility,
            },
        },
    } = state;

    return {
        canvasReady,
        initialObject,
        canvasInstance: canvasInstance as Canvas3d,
        jobInstance: jobInstance as Job,
        frameData,
        contextMenuVisibility,
        annotations,
        hiddenZLayers: getHiddenZLayers(state),
        frameFetching,
        frame,
        cameraRayPoints: cameraRays[frame]?.length ? cameraRays[frame] : EMPTY_CAMERA_RAY_POINTS,
        opacity,
        colorBy,
        selectedOpacity,
        outlined,
        outlineColor,
        orientationVisibility,
        controlPointsSize,
        focusedObjectPadding,
        activeLabelID,
        activatedStateID,
        activeObjectType,
        resetZoom,
        workspace,
    };
}

function mapDispatchToProps(dispatch: any): DispatchToProps {
    return {
        onSetupCanvas(): void {
            dispatch(confirmCanvasReadyAsync());
        },
        onResetCanvas(): void {
            dispatch(resetCanvas());
        },
        onCreateAnnotations(states: ObjectState[]): void {
            dispatch(createAnnotationsAsync(states));
        },
        onGroupAnnotations(states: ObjectState[]): void {
            dispatch(groupAnnotationsAsync(states));
        },
        onMergeAnnotations(states: ObjectState[]): void {
            dispatch(mergeAnnotationsAsync(states));
        },
        onSplitAnnotations(state: ObjectState): void {
            dispatch(splitAnnotationsAsync(state));
        },
        onActivateObject(activatedStateID: number | null): void {
            if (activatedStateID === null) {
                dispatch(updateCanvasContextMenu(false, 0, 0));
            }

            dispatch(activateObject(activatedStateID, null, null));
        },
        onExpandObject(objectState: ObjectState): void {
            dispatch(collapseObjectItems([objectState], false));
        },
        onUpdateAnnotations(states: ObjectState[]): void {
            dispatch(updateAnnotationsAsync(states));
        },
        onUpdateContextMenu(
            visible: boolean,
            left: number,
            top: number,
            type: ContextMenuType,
            pointID?: number,
        ): void {
            dispatch(updateCanvasContextMenu(visible, left, top, pointID, type));
        },
        updateActiveControl(activeControl: ActiveControl): void {
            dispatch(updateActiveControlAction(activeControl));
        },
        onGetDataFailed(error: Error): void {
            dispatch(getDataFailed(error));
        },
        onCanvasErrorOccurred(error: Error): void {
            dispatch(canvasErrorOccurred(error));
        },
    };
}

type Props = StateToProps & DispatchToProps;

const Spinner = React.memo(() => (
    <div className='cvat-spinner-container'>
        <Spin className='cvat-spinner' />
    </div>
));

export const PerspectiveViewComponent = React.memo(
    (): JSX.Element => {
        const ref = useRef<HTMLDivElement>(null);
        const dispatch = useDispatch();
        const {
            canvas,
            canvasIsReady,
            keyMap,
            normalizedKeyMap,
            annotations,
            activatedStateID,
            hiddenZLayers,
            cameraRayCount,
        } = useSelector((state: CombinedState) => ({
            canvas: state.annotation.canvas.instance as Canvas3d,
            canvasIsReady: state.annotation.canvas.ready,
            keyMap: state.shortcuts.keyMap,
            normalizedKeyMap: state.shortcuts.normalizedKeyMap,
            annotations: state.annotation.annotations.states as ObjectState[],
            activatedStateID: state.annotation.annotations.activatedStateID,
            hiddenZLayers: getHiddenZLayers(state),
            cameraRayCount: state.annotation.canvas.cameraRays[state.annotation.player.frame.number]?.length || 0,
            frame: state.annotation.player.frame.number,
        }), shallowEqual);

        const cameraControl = (action: CameraAction): void => {
            canvas.cameraControl(action);
        };

        const navigateObject = (step: number): void => {
            const filteredStates = annotations.filter(
                (state) => !state.outside && !state.hidden && !hiddenZLayers.has(state.zOrder),
            );

            if (!filteredStates.length) {
                return;
            }

            const currentIndex = filteredStates.findIndex((state) => state.clientID === activatedStateID);
            let nextIndex = currentIndex + step;

            if (nextIndex > filteredStates.length - 1) {
                nextIndex = 0;
            } else if (nextIndex < 0) {
                nextIndex = filteredStates.length - 1;
            }

            const nextState = filteredStates[nextIndex];

            if (!nextState || nextState.clientID === null || nextState.clientID === activatedStateID) {
                return;
            }

            dispatch(activateObject(nextState.clientID, null, null));
            canvas.activate(nextState.clientID);

            // Center camera on the selected object in 3D workspace
            canvas.focus(nextState.clientID);

            scrollAndExpandState(nextState, (state) => {
                dispatch(collapseObjectItems([state], false));
            });
        };

        const handlers: Record<keyof typeof componentShortcuts, (event?: KeyboardEvent) => void> = {
            TILT_UP: () => cameraControl(CameraAction.ROTATE_UP),
            TILT_DOWN: () => cameraControl(CameraAction.ROTATE_DOWN),
            ROTATE_LEFT: () => cameraControl(CameraAction.ROTATE_LEFT),
            ROTATE_RIGHT: () => cameraControl(CameraAction.ROTATE_RIGHT),
            MOVE_UP: () => cameraControl(CameraAction.MOVE_UP),
            MOVE_DOWN: () => cameraControl(CameraAction.MOVE_DOWN),
            MOVE_LEFT: () => cameraControl(CameraAction.MOVE_LEFT),
            MOVE_RIGHT: () => cameraControl(CameraAction.MOVE_RIGHT),
            ZOOM_IN: () => cameraControl(CameraAction.ZOOM_IN),
            ZOOM_OUT: () => cameraControl(CameraAction.ZOOM_OUT),
            NEXT_OBJECT: (event?: KeyboardEvent) => {
                if (event) {
                    event.preventDefault();
                }
                navigateObject(1);
            },
            PREVIOUS_OBJECT: (event?: KeyboardEvent) => {
                if (event) {
                    event.preventDefault();
                }
                navigateObject(-1);
            },
        };

        function ArrowGroup(): JSX.Element {
            return (
                <div className='cvat-canvas3d-perspective-arrow-directions'>
                    <div>
                        <CVATTooltip
                            title={`Rotate camera up ${normalizedKeyMap.TILT_UP}`}
                            placement='topRight'
                        >
                            <Button
                                size='small'
                                onClick={() => cameraControl(CameraAction.ROTATE_UP)}
                                className='cvat-canvas3d-perspective-arrow-directions-icons-up'
                            >
                                <Icon
                                    component={CameraRotateRightIcon}
                                    className='cvat-canvas3d-rotation-icon cvat-canvas3d-rotation-icon-vertical-up'
                                />
                            </Button>
                        </CVATTooltip>
                    </div>
                    <div>
                        <CVATTooltip
                            title={`Rotate camera left ${normalizedKeyMap.ROTATE_LEFT}`}
                            placement='topRight'
                        >
                            <Button
                                size='small'
                                onClick={() => cameraControl(CameraAction.ROTATE_LEFT)}
                                className='cvat-canvas3d-perspective-arrow-directions-icons-left'
                            >
                                <Icon
                                    component={CameraRotateRightIcon}
                                    className='cvat-canvas3d-rotation-icon cvat-canvas3d-rotation-icon-horizontal-left'
                                />
                            </Button>
                        </CVATTooltip>
                        <CVATTooltip
                            title={`Rotate camera down ${normalizedKeyMap.TILT_DOWN}`}
                            placement='topRight'
                        >
                            <Button
                                size='small'
                                onClick={() => cameraControl(CameraAction.ROTATE_DOWN)}
                                className='cvat-canvas3d-perspective-arrow-directions-icons-bottom'
                            >
                                <Icon
                                    component={CameraRotateRightIcon}
                                    className='cvat-canvas3d-rotation-icon cvat-canvas3d-rotation-icon-vertical-down'
                                />
                            </Button>
                        </CVATTooltip>
                        <CVATTooltip
                            title={`Rotate camera right ${normalizedKeyMap.ROTATE_RIGHT}`}
                            placement='topRight'
                        >
                            <Button
                                size='small'
                                onClick={() => cameraControl(CameraAction.ROTATE_RIGHT)}
                                className='cvat-canvas3d-perspective-arrow-directions-icons-right'
                            >
                                <Icon
                                    component={CameraRotateRightIcon}
                                    className='cvat-canvas3d-rotation-icon cvat-canvas3d-rotation-icon-horizontal-right'
                                />
                            </Button>
                        </CVATTooltip>
                    </div>
                </div>
            );
        }

        function ControlGroup(): JSX.Element {
            return (
                <span className='cvat-canvas3d-perspective-directions'>
                    <CVATTooltip title={`Move camera up ${normalizedKeyMap.MOVE_UP}`} placement='topLeft'>
                        <Button
                            size='small'
                            onClick={() => cameraControl(CameraAction.MOVE_UP)}
                            className='cvat-canvas3d-perspective-directions-icon cvat-canvas3d-perspective-move-up'
                        >
                            <ArrowUpOutlined />
                        </Button>
                    </CVATTooltip>
                    <CVATTooltip title={`Zoom camera in ${normalizedKeyMap.ZOOM_IN}`} placement='topLeft'>
                        <Button
                            size='small'
                            onClick={() => cameraControl(CameraAction.ZOOM_IN)}
                            className='cvat-canvas3d-perspective-directions-icon cvat-canvas3d-perspective-zoom-in'
                        >
                            <ZoomInOutlined />
                        </Button>
                    </CVATTooltip>
                    <CVATTooltip title={`Move camera down ${normalizedKeyMap.MOVE_DOWN}`} placement='topLeft'>
                        <Button
                            size='small'
                            onClick={() => cameraControl(CameraAction.MOVE_DOWN)}
                            className='cvat-canvas3d-perspective-directions-icon cvat-canvas3d-perspective-move-down'
                        >
                            <ArrowDownOutlined />
                        </Button>
                    </CVATTooltip>
                    <br />
                    <CVATTooltip title={`Move camera left ${normalizedKeyMap.MOVE_LEFT}`} placement='topLeft'>
                        <Button
                            size='small'
                            onClick={() => cameraControl(CameraAction.MOVE_LEFT)}
                            className='cvat-canvas3d-perspective-directions-icon cvat-canvas3d-perspective-move-left'
                        >
                            <ArrowLeftOutlined />
                        </Button>
                    </CVATTooltip>
                    <CVATTooltip title={`Zoom camera out ${normalizedKeyMap.ZOOM_OUT}`} placement='topLeft'>
                        <Button
                            size='small'
                            onClick={() => cameraControl(CameraAction.ZOOM_OUT)}
                            className='cvat-canvas3d-perspective-directions-icon cvat-canvas3d-perspective-zoom-out'
                        >
                            <ZoomOutOutlined />
                        </Button>
                    </CVATTooltip>
                    <CVATTooltip title={`Move camera right ${normalizedKeyMap.MOVE_RIGHT}`} placement='topLeft'>
                        <Button
                            size='small'
                            onClick={() => cameraControl(CameraAction.MOVE_RIGHT)}
                            className='cvat-canvas3d-perspective-directions-icon cvat-canvas3d-perspective-move-right'
                        >
                            <ArrowRightOutlined />
                        </Button>
                    </CVATTooltip>
                </span>
            );
        }

        function ToolsGroup(): JSX.Element | null {
            if (!cameraRayCount) {
                return null;
            }

            return (
                <div className='cvat-canvas3d-perspective-tools-group'>
                    <CVATTooltip title='Remove all camera rays for the current frame.'>
                        <Button
                            size='small'
                            onClick={() => dispatch(clearCurrentFrameCameraRays())}
                        >
                            Remove all rays
                        </Button>
                    </CVATTooltip>
                </div>
            );
        }

        useEffect(() => {
            if (ref.current) {
                ref.current.appendChild(canvas.html().perspective);
            }
        }, []);

        return (
            <div className='cvat-canvas3d-perspective'>
                {!canvasIsReady && <Spinner />}
                <div
                    className='cvat-canvas-container cvat-canvas-container-overflow'
                    ref={ref}
                />
                <GlobalHotKeys handlers={handlers} keyMap={subKeyMap(componentShortcuts, keyMap)} />
                <ToolsGroup />
                <ArrowGroup />
                <ControlGroup />
            </div>
        );
    },
);

export const TopViewComponent = React.memo(
    (): JSX.Element => {
        const ref = useRef<HTMLDivElement>(null);
        const { canvas, canvasIsReady } = useSelector((state: CombinedState) => ({
            canvas: state.annotation.canvas.instance as Canvas3d,
            canvasIsReady: state.annotation.canvas.ready,
        }), shallowEqual);

        useEffect(() => {
            if (ref.current) {
                ref.current.appendChild(canvas.html().top);
            }
        }, []);

        return (
            <div className='cvat-canvas3d-orthographic-view cvat-canvas3d-topview'>
                {!canvasIsReady && <Spinner />}
                <div className='cvat-canvas3d-header'>Top</div>
                <div
                    className='cvat-canvas3d-fullsize'
                    ref={ref}
                />
            </div>
        );
    },
);

export const SideViewComponent = React.memo(
    (): JSX.Element => {
        const ref = useRef<HTMLDivElement>(null);
        const { canvas, canvasIsReady } = useSelector((state: CombinedState) => ({
            canvas: state.annotation.canvas.instance as Canvas3d,
            canvasIsReady: state.annotation.canvas.ready,
        }), shallowEqual);

        useEffect(() => {
            if (ref.current) {
                ref.current.appendChild(canvas.html().side);
            }
        }, []);

        return (
            <div className='cvat-canvas3d-orthographic-view cvat-canvas3d-sideview'>
                {!canvasIsReady && <Spinner />}
                <div className='cvat-canvas3d-header'>Side</div>
                <div
                    className='cvat-canvas3d-fullsize'
                    ref={ref}
                />
            </div>
        );
    },
);

export const FrontViewComponent = React.memo(
    (): JSX.Element => {
        const ref = useRef<HTMLDivElement>(null);
        const { canvas, canvasIsReady } = useSelector((state: CombinedState) => ({
            canvas: state.annotation.canvas.instance as Canvas3d,
            canvasIsReady: state.annotation.canvas.ready,
        }), shallowEqual);

        useEffect(() => {
            if (ref.current) {
                ref.current.appendChild(canvas.html().front);
            }
        }, []);

        return (
            <div className='cvat-canvas3d-orthographic-view cvat-canvas3d-frontview'>
                {!canvasIsReady && <Spinner />}
                <div className='cvat-canvas3d-header'>Front</div>
                <div
                    className='cvat-canvas3d-fullsize'
                    ref={ref}
                />
            </div>
        );
    },
);

const Canvas3DWrapperComponent = React.memo((props: Props): null => {
    const animateId = useRef(0);
    const focusedCanvas = useRef<Canvas3d | null>(null);

    const {
        canvasReady,
        initialObject,
        opacity,
        outlined,
        outlineColor,
        orientationVisibility,
        controlPointsSize,
        focusedObjectPadding,
        selectedOpacity,
        colorBy,
        contextMenuVisibility,
        frameData,
        annotations,
        hiddenZLayers,
        frame,
        cameraRayPoints,
        jobInstance,
        activeLabelID,
        activatedStateID,
        resetZoom,
        activeObjectType,
        onResetCanvas,
        onSetupCanvas,
        updateActiveControl,
        onCreateAnnotations,
        onMergeAnnotations,
        onSplitAnnotations,
        onGroupAnnotations,
        onGetDataFailed,
        onCanvasErrorOccurred,
        onActivateObject,
        onUpdateContextMenu,
    } = props;

    const { canvasInstance } = props as { canvasInstance: Canvas3d };
    const calibratedRelatedImagesMetadata = frameData?.calibratedRelatedImagesMetadata;

    const onCanvasSetup = (): void => {
        onSetupCanvas();
    };

    const onCanvasDragStart = (): void => {
        updateActiveControl(ActiveControl.DRAG_CANVAS);
    };

    const onCanvasDragDone = (): void => {
        updateActiveControl(ActiveControl.CURSOR);
    };

    const onCanvasErrorOccurrence = useCallback((event: any): void => {
        const { exception, domain } = event.detail;
        if (domain === 'data fetching') {
            onGetDataFailed(exception);
        } else {
            onCanvasErrorOccurred(exception);
        }
    }, [onGetDataFailed, onCanvasErrorOccurred]);

    const animateCanvas = (): void => {
        canvasInstance.render();
        animateId.current = requestAnimationFrame(animateCanvas);
    };

    const updateCanvas = (): void => {
        if (frameData !== null) {
            canvasInstance.setup(
                frameData,
                annotations.filter((state) => (
                    state.objectType !== ObjectType.TAG && !hiddenZLayers.has(state.zOrder)
                )),
            );
        }
    };

    const onCanvasCancel = (): void => {
        onResetCanvas();
    };

    const onCanvasShapeDrawn = (event: any): void => {
        if (!event.detail.continue) {
            updateActiveControl(ActiveControl.CURSOR);
        }

        const { state, duration } = event.detail;
        const isDrawnFromScratch = !state.label;
        if (isDrawnFromScratch) {
            jobInstance.logger.log(EventScope.drawObject, { count: 1, duration });
        } else {
            jobInstance.logger.log(EventScope.pasteObject, { count: 1, duration });
        }

        state.objectType = state.objectType || activeObjectType;
        state.label = state.label || jobInstance.labels.filter((label: any) => label.id === activeLabelID)[0];
        state.occluded = state.occluded || false;
        state.frame = frame;
        state.zOrder = 0;
        const objectState = new cvat.classes.ObjectState(state);
        onCreateAnnotations([objectState]);
    };

    const onCanvasClick = (e: MouseEvent): void => {
        if (contextMenuVisibility) {
            onUpdateContextMenu(false, e.clientX, e.clientY, ContextMenuType.CANVAS_SHAPE);
        }
    };

    const initialSetup = (): void => {
        const canvasInstanceDOM = canvasInstance.html() as ViewsDOM;
        canvasInstanceDOM.perspective.addEventListener('canvas.setup', () => {
            canvasInstance.fit();
        }, { once: true });
        canvasInstanceDOM.perspective.addEventListener('canvas.setup', onCanvasSetup);
        canvasInstanceDOM.perspective.addEventListener('canvas.canceled', onCanvasCancel);
        canvasInstanceDOM.perspective.addEventListener('canvas.dragstart', onCanvasDragStart);
        canvasInstanceDOM.perspective.addEventListener('canvas.dragstop', onCanvasDragDone);
    };

    const onCanvasShapeSelected = (event: any): void => {
        const { clientID } = event.detail;
        onActivateObject(clientID);
        canvasInstance.activate(clientID);
    };

    const onCanvasShapeClicked = (event: CustomEvent<{ clientID: number | null }>): void => {
        const { onExpandObject } = props;
        const { clientID } = event.detail;

        if (clientID === null) {
            return;
        }

        const objectState = annotations.find((state) => state.clientID === clientID);

        if (!objectState) {
            return;
        }

        scrollAndExpandState(objectState, onExpandObject);
    };

    const onCanvasEditDone = (event: any): void => {
        const { onUpdateAnnotations } = props;
        const { state, points } = event.detail;
        state.points = points;
        onUpdateAnnotations([state]);
    };

    useEffect(() => {
        const canvasInstanceDOM = canvasInstance.html();

        initialSetup();
        updateCanvas();
        animateCanvas();

        return () => {
            canvasInstanceDOM.perspective.removeEventListener('canvas.setup', onCanvasSetup);
            canvasInstanceDOM.perspective.removeEventListener('canvas.canceled', onCanvasCancel);
            canvasInstanceDOM.perspective.removeEventListener('canvas.dragstart', onCanvasDragStart);
            canvasInstanceDOM.perspective.removeEventListener('canvas.dragstop', onCanvasDragDone);
            cancelAnimationFrame(animateId.current);
        };
    }, []);

    useEffect(() => {
        const canvasInstanceDOM = canvasInstance.html();
        canvasInstanceDOM.perspective.addEventListener('canvas.error', onCanvasErrorOccurrence);

        return () => {
            canvasInstanceDOM.perspective.removeEventListener('canvas.error', onCanvasErrorOccurrence);
        };
    }, [onCanvasErrorOccurrence, canvasInstance]);

    useEffect(() => {
        canvasInstance.activate(activatedStateID);
    }, [activatedStateID]);

    useEffect(() => {
        if (!canvasReady || !initialObject || focusedCanvas.current === canvasInstance) return;

        const target = annotations.find((state) => (
            state.serverID === initialObject.serverID && state.objectType === initialObject.type && !state.outside
        ));
        if (typeof target?.clientID !== 'number') return;

        focusedCanvas.current = canvasInstance;
        onActivateObject(target.clientID);
        canvasInstance.activate(target.clientID);
        canvasInstance.focus(target.clientID);
        scrollAndExpandState(target, props.onExpandObject);
    }, [canvasReady, initialObject, canvasInstance, annotations, onActivateObject, props.onExpandObject]);

    useEffect(() => {
        let listener: EventListener | null = null;
        if (resetZoom) {
            listener = () => canvasInstance.fit();
            canvasInstance.html().perspective.addEventListener('canvas.setup', listener);
        }

        return () => {
            if (listener) {
                canvasInstance.html().perspective.removeEventListener('canvas.setup', listener);
            }
        };
    }, [resetZoom]);

    const onContextMenu = (event: any): void => {
        onActivateObject(event.detail.clientID);
        onUpdateContextMenu(
            event.detail.clientID !== null,
            event.detail.clientX,
            event.detail.clientY,
            ContextMenuType.CANVAS_SHAPE,
        );
    };

    const onCanvasObjectsGrouped = (event: CustomEvent<{ states: ObjectState[] }>): void => {
        const { states } = event.detail;
        updateActiveControl(ActiveControl.CURSOR);
        onGroupAnnotations(states);
    };

    const onCanvasObjectsMerged = (event: CustomEvent<{ states: ObjectState[] }>): void => {
        const { states } = event.detail;
        onMergeAnnotations(states);
    };

    const onCanvasTrackSplitted = (event: CustomEvent<{ state: ObjectState }>): void => {
        const { state } = event.detail;
        onSplitAnnotations(state);
    };

    const onCanvasDoubleClicked = (event: CustomEvent<{ clientID: number | null }>): void => {
        const { clientID } = event.detail;

        if (clientID === null) {
            return;
        }

        onActivateObject(clientID);
        canvasInstance.activate(clientID);

        if (contextMenuVisibility) {
            onUpdateContextMenu(false, 0, 0, ContextMenuType.CANVAS_SHAPE);
        }
    };

    useEffect(() => {
        canvasInstance.configure({
            colorBy,
            shapeOpacity: opacity,
            selectedShapeOpacity: selectedOpacity,
            orientationVisibility,
            outlinedBorders: outlined ? outlineColor : false,
            controlPointsSize,
            focusedObjectPadding,
        });
    }, [
        opacity, outlined, outlineColor,
        selectedOpacity, colorBy, focusedObjectPadding,
        orientationVisibility, controlPointsSize,

    ]);

    useEffect(() => {
        const canvasInstanceDOM = canvasInstance.html() as ViewsDOM;
        updateCanvas();
        canvasInstanceDOM.perspective.addEventListener('canvas.drawn', onCanvasShapeDrawn);
        canvasInstanceDOM.perspective.addEventListener('canvas.selected', onCanvasShapeSelected);
        canvasInstanceDOM.perspective.addEventListener('canvas.clicked', onCanvasShapeClicked as EventListener);
        canvasInstanceDOM.perspective.addEventListener('canvas.edited', onCanvasEditDone);
        canvasInstanceDOM.perspective.addEventListener('canvas.contextmenu', onContextMenu);
        canvasInstanceDOM.perspective.addEventListener('click', onCanvasClick);
        canvasInstanceDOM.perspective.addEventListener('canvas.grouped', onCanvasObjectsGrouped as EventListener);
        canvasInstanceDOM.perspective.addEventListener('canvas.merged', onCanvasObjectsMerged as EventListener);
        canvasInstanceDOM.perspective.addEventListener('canvas.splitted', onCanvasTrackSplitted as EventListener);
        canvasInstanceDOM.perspective.addEventListener('canvas.doubleclicked', onCanvasDoubleClicked as EventListener);

        return () => {
            canvasInstanceDOM.perspective.removeEventListener('canvas.drawn', onCanvasShapeDrawn);
            canvasInstanceDOM.perspective.removeEventListener('canvas.selected', onCanvasShapeSelected);
            canvasInstanceDOM.perspective.removeEventListener('canvas.clicked', onCanvasShapeClicked as EventListener);
            canvasInstanceDOM.perspective.removeEventListener('canvas.edited', onCanvasEditDone);
            canvasInstanceDOM.perspective.removeEventListener('canvas.contextmenu', onContextMenu);
            canvasInstanceDOM.perspective.removeEventListener('click', onCanvasClick);
            canvasInstanceDOM.perspective.removeEventListener('canvas.grouped', onCanvasObjectsGrouped as EventListener);
            canvasInstanceDOM.perspective.removeEventListener('canvas.merged', onCanvasObjectsMerged as EventListener);
            canvasInstanceDOM.perspective.removeEventListener('canvas.splitted', onCanvasTrackSplitted as EventListener);
            canvasInstanceDOM.perspective.removeEventListener('canvas.doubleclicked', onCanvasDoubleClicked as EventListener);
        };
    }, [
        frameData,
        annotations,
        hiddenZLayers,
        activeLabelID,
        contextMenuVisibility,
        activeObjectType,
    ]);

    useEffect(() => {
        if (!calibratedRelatedImagesMetadata) {
            canvasInstance.setCameraRays([]);
            return;
        }

        const cameraRays = cameraRayPoints.reduce<CameraRayData[]>((rays, cameraRayPoint) => {
            const metadata = getRelatedImageMetadata(
                calibratedRelatedImagesMetadata,
                cameraRayPoint.relatedImageName,
            );
            if (!metadata) {
                return rays;
            }

            const ray = cameraRayFromImagePoint(metadata, cameraRayPoint.pixel);
            if (ray) {
                rays.push({ ray, color: cameraRayPoint.color });
            }

            return rays;
        }, []);
        canvasInstance.setCameraRays(cameraRays);
    }, [cameraRayPoints, calibratedRelatedImagesMetadata]);

    return null;
});

export default connect(mapStateToProps, mapDispatchToProps)(Canvas3DWrapperComponent);
