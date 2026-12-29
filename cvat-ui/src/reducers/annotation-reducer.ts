// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import _ from 'lodash';
import { AnyAction } from 'redux';
import { AnnotationActionTypes } from 'actions/annotation-actions';
import { ReviewActionTypes } from 'actions/review-actions';
import { JobsActionTypes } from 'actions/jobs-actions';
import { AuthActionTypes } from 'actions/auth-actions';
import { BoundariesActionTypes } from 'actions/boundaries-actions';
import { Canvas, CanvasMode, RenderData } from 'cvat-canvas-wrapper';
import { Canvas3d } from 'cvat-canvas3d-wrapper';
import {
    DimensionType, getCore, JobStage, Label, LabelType, ObjectState, ObjectType, ShapeType,
} from 'cvat-core-wrapper';
import { sanitizeSelectedObjectIDs } from 'utils/multi-selection';
import {
    ActiveControl,
    AnnotationState,
    ContextMenuType,
    NavigationType,
    Workspace,
} from '.';

const cvat = getCore();

function getAnnotationsRenderData(states: ObjectState[], filters: object[]): RenderData {
    return {
        visibleSkeletonElements: cvat.utils.getVisibleSkeletonElements(states, filters),
    };
}

function updateActivatedStateID(newStates: ObjectState[], prevActivatedStateID: number | null): number | null {
    return prevActivatedStateID === null ||
        newStates.some((_state: ObjectState) => _state.clientID === prevActivatedStateID) ?
        prevActivatedStateID :
        null;
}

function computeZRange(states: ObjectState[]): [number, number] {
    const layerStates = states.filter((state: ObjectState): boolean => state.objectType !== ObjectType.TAG);
    let minZ = layerStates.length ? layerStates[0].zOrder : 0;
    let maxZ = layerStates.length ? layerStates[0].zOrder : 0;

    layerStates.forEach((state: ObjectState): void => {
        minZ = Math.min(minZ, state.zOrder);
        maxZ = Math.max(maxZ, state.zOrder);
    });

    return [minZ, maxZ];
}

export function labelShapeType(labelData?: Label | Partial<LabelType>): ShapeType | null {
    const labelType = labelData instanceof Label ? labelData.type : labelData;
    if (labelType) {
        if (Object.values(ShapeType).includes(labelType as any)) {
            return labelType as unknown as ShapeType;
        }

        if (labelType === LabelType.TAG) {
            return null;
        }
    }

    return ShapeType.RECTANGLE;
}

const defaultState: AnnotationState = {
    activities: {
        loads: {},
    },
    canvas: {
        contextMenu: {
            visible: false,
            left: 0,
            top: 0,
            type: ContextMenuType.CANVAS_SHAPE,
            pointID: null,
            clientID: null,
            parentID: null,
        },
        brushTools: {
            visible: false,
            top: 0,
            left: 0,
        },
        history: {},
        instance: null,
        ready: false,
        activeControl: ActiveControl.CURSOR,
        cameraRays: {},
        activeObjectHidden: false,
    },
    job: {
        openTime: null,
        labels: [],
        requestedId: null,
        loadRequest: null,
        queryParameters: {
            initialOpenGuide: false,
            defaultLabel: null,
            defaultPointsCount: null,
            defaultRotated: false,
        },
        groundTruthInfo: {
            validationLayout: null,
            groundTruthJobFramesMeta: null,
            groundTruthInstance: null,
        },
        frameNumbers: [],
        instance: null,
        meta: null,
        attributes: {},
        fetching: false,
        saving: false,
    },
    player: {
        frame: {
            number: 0,
            filename: '',
            data: null,
            relatedFiles: 0,
            fetching: false,
            delay: 0,
            changeTime: null,
            changeFrameEvent: null,
        },
        navigationType: NavigationType.REGULAR,
        ranges: '',
        playing: false,
        frameAngles: [],
        navigationBlocked: false,
        hoveredChapter: null,
    },
    drawing: {
        activeShapeType: ShapeType.RECTANGLE,
        activeLabelID: null,
        activeObjectType: ObjectType.SHAPE,
        activeInteractorParameters: {},
    },
    editing: {
        objectState: null,
    },
    annotations: {
        activatedStateID: null,
        activatedElementID: null,
        activatedAttributeID: null,
        selectedStatesID: [],
        highlightedConflict: null,
        saving: {
            forceExit: false,
            uploading: false,
        },
        collapsed: {},
        collapsedAll: true,
        states: [],
        filters: [],
        renderData: {
            visibleSkeletonElements: {},
        },
        resetGroupFlag: false,
        initialized: false,
        history: {
            undo: [],
            redo: [],
        },
        zLayer: {
            min: 0,
            max: 0,
            cur: 0,
            hiddenByFrame: new Map<number, Set<number>>([[0, new Set<number>()]]),
        },
    },
    remove: {
        objectState: null,
        force: false,
    },
    statistics: {
        visible: false,
        collecting: false,
        data: null,
    },
    search: {
        visible: false,
    },
    propagate: {
        visible: false,
    },
    simplify: {
        objectState: null,
        originalPoints: null,
    },
    colors: [],
    sidebarCollapsed: false,
    appearanceCollapsed: false,
    filtersPanelVisible: false,
    workspace: Workspace.STANDARD,
};

export default (state = defaultState, action: AnyAction): AnnotationState => {
    switch (action.type) {
        case AnnotationActionTypes.GET_JOB: {
            return {
                ...state,
                job: {
                    ...state.job,
                    instance: null,
                    requestedId: action.payload.requestedId,
                    loadRequest: action.payload.request,
                    fetching: true,
                },
                annotations: {
                    ...state.annotations,
                    initialized: false,
                },
            };
        }
        case BoundariesActionTypes.RESET_AFTER_ERROR:
        case AnnotationActionTypes.GET_JOB_SUCCESS: {
            const {
                job,
                jobMeta,
                openTime,
                frameNumbers,
                frameNumber: number,
                frameFilename: filename,
                relatedFiles,
                colors,
                filters,
                frameData: data,
                queryParameters,
                groundTruthInstance,
                groundTruthJobFramesMeta,
                validationLayout,
            } = action.payload;

            const defaultLabel = job.labels.length ? job.labels[0] : null;
            const isReview = job.stage === JobStage.VALIDATION;
            let workspaceSelected = null;
            let activeObjectType;
            let activeShapeType = null;
            if (defaultLabel?.type === LabelType.TAG) {
                activeObjectType = ObjectType.TAG;
            } else {
                activeShapeType = labelShapeType(defaultLabel);
                activeObjectType = job.mode === 'interpolation' ? ObjectType.TRACK : ObjectType.SHAPE;
            }

            if (job.dimension === DimensionType.DIMENSION_1D) {
                workspaceSelected = Workspace.AUDIO;
            } else if (job.dimension === DimensionType.DIMENSION_2D) {
                if (queryParameters.initialWorkspace !== Workspace.STANDARD3D) {
                    workspaceSelected = queryParameters.initialWorkspace;
                }
                workspaceSelected = workspaceSelected || (isReview ? Workspace.REVIEW : Workspace.STANDARD);
            } else {
                workspaceSelected = queryParameters.initialWorkspace === Workspace.REVIEW || isReview ?
                    Workspace.REVIEW : Workspace.STANDARD3D;
                activeShapeType = ShapeType.CUBOID;
            }

            if (state.canvas.instance) {
                state.canvas.instance.destroy();
            }

            let canvas: Canvas | Canvas3d | null = null;
            if (job.dimension === DimensionType.DIMENSION_3D) {
                canvas = new Canvas3d();
            } else if (job.dimension === DimensionType.DIMENSION_2D) {
                canvas = new Canvas();
            }

            return {
                ...state,
                job: {
                    ...state.job,
                    openTime,
                    frameNumbers,
                    fetching: false,
                    instance: job,
                    meta: jobMeta,
                    labels: job.labels,
                    attributes: job.labels
                        .reduce((acc: Record<number, Label['attributes']>, label: Label) => {
                            acc[label.id!] = label.attributes;
                            return acc;
                        }, {}),
                    groundTruthInfo: {
                        validationLayout,
                        groundTruthInstance,
                        groundTruthJobFramesMeta,
                    },
                    queryParameters: {
                        initialOpenGuide: queryParameters.initialOpenGuide,
                        defaultLabel: queryParameters.defaultLabel,
                        defaultPointsCount: queryParameters.defaultPointsCount,
                        defaultRotated: queryParameters.defaultRotated,
                    },
                },
                annotations: {
                    ...state.annotations,
                    filters,
                    initialized: false,
                    zLayer: {
                        ...state.annotations.zLayer,
                        cur: 0,
                        hiddenByFrame: new Map<number, Set<number>>([[number, new Set<number>()]]),
                    },
                },
                player: {
                    ...state.player,
                    frame: {
                        ...state.player.frame,
                        filename,
                        relatedFiles,
                        number,
                        data,
                    },
                    frameAngles: Array(job.stopFrame - job.startFrame + 1).fill(0),
                },
                drawing: {
                    ...state.drawing,
                    activeLabelID: defaultLabel ? defaultLabel.id : null,
                    activeObjectType,
                    activeShapeType,
                },
                canvas: {
                    ...state.canvas,
                    instance: canvas,
                    cameraRays: {},
                },
                colors,
                workspace: isReview && job.dimension === DimensionType.DIMENSION_2D ?
                    Workspace.REVIEW : workspaceSelected,
            };
        }
        case AnnotationActionTypes.GET_JOB_FAILED: {
            return {
                ...state,
                job: {
                    ...state.job,
                    instance: undefined,
                    fetching: false,
                },
            };
        }
        case AnnotationActionTypes.HOVERED_CHAPTER: {
            return {
                ...state,
                player: {
                    ...state.player,
                    hoveredChapter: action.payload.id,
                },
            };
        }
        case JobsActionTypes.UPDATE_JOB_SUCCESS: {
            // Job.save() mutates the instance. A previous editor can finish saving after a new one opens.
            if (state.job.instance !== action.payload.job) return state;

            return {
                ...state,
                job: { ...state.job },
            };
        }
        case AnnotationActionTypes.GET_DATA_FAILED: {
            return {
                ...state,
                player: {
                    ...state.player,
                    frame: {
                        ...state.player.frame,
                        fetching: false,
                    },
                },
            };
        }
        case AnnotationActionTypes.CHANGE_FRAME: {
            return {
                ...state,
                player: {
                    ...state.player,
                    frame: {
                        ...state.player.frame,
                        fetching: true,
                    },
                },
                canvas: {
                    ...state.canvas,
                    ready: false,
                },
            };
        }
        case AnnotationActionTypes.CHANGE_FRAME_SUCCESS: {
            const { activatedStateID } = state.annotations;
            const {
                number,
                data,
                filename,
                relatedFiles,
                states,
                selectedStatesID,
                history,
                delay,
                changeTime,
                changeFrameEvent,
            } = action.payload;
            const [minZ, maxZ] = computeZRange(states);
            const currentZLayer = state.annotations.initialized ? state.annotations.zLayer.cur : maxZ;
            const hiddenByFrame = new Map(state.annotations.zLayer.hiddenByFrame);
            if (!hiddenByFrame.has(number)) {
                hiddenByFrame.set(number, new Set<number>());
            }

            return {
                ...state,
                player: {
                    ...state.player,
                    frame: {
                        data,
                        filename,
                        relatedFiles,
                        number,
                        fetching: false,
                        changeTime,
                        delay,
                        changeFrameEvent,
                    },
                },
                annotations: {
                    ...state.annotations,
                    activatedStateID: updateActivatedStateID(states, activatedStateID),
                    selectedStatesID,
                    highlightedConflict: null,
                    states,
                    initialized: true,
                    renderData: getAnnotationsRenderData(states, state.annotations.filters),
                    history,
                    zLayer: {
                        ...state.annotations.zLayer,
                        min: minZ,
                        max: maxZ,
                        // The selected layer may be empty, so only initialize it when the job first opens.
                        cur: currentZLayer,
                        hiddenByFrame,
                    },
                },
            };
        }
        case AnnotationActionTypes.CHANGE_FRAME_FAILED: {
            return {
                ...state,
                player: {
                    ...state.player,
                    frame: {
                        ...state.player.frame,
                        fetching: false,
                        changeFrameEvent: null,
                    },
                },
            };
        }
        case AnnotationActionTypes.ROTATE_FRAME: {
            const { offset, angle, rotateAll } = action.payload;
            return {
                ...state,
                player: {
                    ...state.player,
                    frameAngles: state.player.frameAngles.map((_angle: number, idx: number) => {
                        if (rotateAll || offset === idx) {
                            return angle;
                        }
                        return _angle;
                    }),
                },
            };
        }
        case AnnotationActionTypes.SAVE_ANNOTATIONS: {
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    saving: {
                        ...state.annotations.saving,
                        uploading: true,
                    },
                },
            };
        }
        case AnnotationActionTypes.SAVE_ANNOTATIONS_SUCCESS:
        case AnnotationActionTypes.SAVE_ANNOTATIONS_FAILED: {
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    saving: {
                        ...state.annotations.saving,
                        uploading: false,
                    },
                },
            };
        }
        case AnnotationActionTypes.SWITCH_PLAY: {
            const { playing } = action.payload;

            return {
                ...state,
                player: {
                    ...state.player,
                    playing,
                },
            };
        }
        case AnnotationActionTypes.CHANGE_SHOW_SEARCH_FRAMES_MODAL: {
            const { visible } = action.payload;

            return {
                ...state,
                search: {
                    ...state.search,
                    visible,
                },
            };
        }
        case AnnotationActionTypes.COLLAPSE_SIDEBAR: {
            return {
                ...state,
                sidebarCollapsed: !state.sidebarCollapsed,
            };
        }
        case AnnotationActionTypes.COLLAPSE_APPEARANCE: {
            return {
                ...state,
                appearanceCollapsed: !state.appearanceCollapsed,
            };
        }
        case AnnotationActionTypes.COLLAPSE_OBJECT_ITEMS: {
            const { states, collapsed } = action.payload;

            const updatedCollapsedStates = { ...state.annotations.collapsed };
            const totalStatesCount = state.annotations.states.length;
            for (const objectState of states) {
                updatedCollapsedStates[objectState.clientID] = collapsed;
                for (const element of objectState.elements) {
                    updatedCollapsedStates[element.clientID] = collapsed;
                }
            }

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    collapsed: updatedCollapsedStates,
                    collapsedAll: states.length === totalStatesCount ? collapsed : state.annotations.collapsedAll,
                },
            };
        }
        case AnnotationActionTypes.CONFIRM_CANVAS_READY: {
            return {
                ...state,
                player: {
                    ...state.player,
                    frame: {
                        ...state.player.frame,
                        changeFrameEvent: null,
                    },
                },
                canvas: {
                    ...state.canvas,
                    ready: true,
                },
            };
        }
        case AnnotationActionTypes.UPDATE_CACHED_CHUNKS: {
            const { ranges } = action.payload;
            return {
                ...state,
                player: {
                    ...state.player,
                    ranges,
                },
            };
        }
        case AnnotationActionTypes.REMEMBER_OBJECT: {
            const { payload } = action;

            let { activeControl } = state.canvas;
            if (payload.updateCurrentControl) {
                if ('activeObjectType' in payload && payload.activeObjectType === ObjectType.TAG) {
                    activeControl = ActiveControl.CURSOR;
                } else if ('activeShapeType' in payload) {
                    const controlMapping = {
                        [ShapeType.RECTANGLE]: ActiveControl.DRAW_RECTANGLE,
                        [ShapeType.POLYGON]: ActiveControl.DRAW_POLYGON,
                        [ShapeType.POLYLINE]: ActiveControl.DRAW_POLYLINE,
                        [ShapeType.POINTS]: ActiveControl.DRAW_POINTS,
                        [ShapeType.ELLIPSE]: ActiveControl.DRAW_ELLIPSE,
                        [ShapeType.CUBOID]: ActiveControl.DRAW_CUBOID,
                        [ShapeType.SKELETON]: ActiveControl.DRAW_SKELETON,
                        [ShapeType.MASK]: ActiveControl.DRAW_MASK,
                    };

                    activeControl = controlMapping[payload.activeShapeType as ShapeType];
                }
            }

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    activatedStateID: null,
                },
                canvas: {
                    ...state.canvas,
                    activeControl,
                },
                drawing: {
                    ...defaultState.drawing,
                    ...payload,
                },
            };
        }
        case AnnotationActionTypes.REPEAT_DRAW_SHAPE: {
            const { activeControl } = action.payload;

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    activatedStateID: null,
                },
                canvas: {
                    ...state.canvas,
                    activeControl,
                },
            };
        }
        case AnnotationActionTypes.UPDATE_ACTIVE_CONTROL: {
            const { activeControl, preserveSelection } = action.payload;

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    activatedStateID: preserveSelection ? state.annotations.activatedStateID : null,
                },
                canvas: {
                    ...state.canvas,
                    activeControl,
                    contextMenu: {
                        ...defaultState.canvas.contextMenu,
                    },
                },
            };
        }
        case AnnotationActionTypes.UPDATE_CAMERA_RAYS: {
            return {
                ...state,
                canvas: {
                    ...state.canvas,
                    cameraRays: {
                        ...state.canvas.cameraRays,
                        [action.payload.frame]: action.payload.cameraRays,
                    },
                },
            };
        }
        case AnnotationActionTypes.REMOVE_CAMERA_RAY: {
            const { number: frame } = state.player.frame;
            const cameraRays = state.canvas.cameraRays[frame] || [];
            const remainingCameraRays = cameraRays.filter((cameraRay) => cameraRay.id !== action.payload.id);

            if (remainingCameraRays.length === cameraRays.length) {
                return state;
            }

            return {
                ...state,
                canvas: {
                    ...state.canvas,
                    cameraRays: {
                        ...state.canvas.cameraRays,
                        [frame]: remainingCameraRays,
                    },
                },
            };
        }
        case AnnotationActionTypes.CLEAR_CONTEXT_IMAGE_CAMERA_RAYS: {
            const { number: frame } = state.player.frame;
            const cameraRays = state.canvas.cameraRays[frame] || [];
            const remainingCameraRays = cameraRays.filter((cameraRay) => (
                cameraRay.relatedImageName !== action.payload.relatedImageName
            ));

            if (remainingCameraRays.length === cameraRays.length) {
                return state;
            }

            return {
                ...state,
                canvas: {
                    ...state.canvas,
                    cameraRays: {
                        ...state.canvas.cameraRays,
                        [frame]: remainingCameraRays,
                    },
                },
            };
        }
        case AnnotationActionTypes.CLEAR_CURRENT_FRAME_CAMERA_RAYS: {
            const { number: frame } = state.player.frame;
            const { cameraRays } = state.canvas;
            if (!(frame in cameraRays)) {
                return state;
            }

            const updatedCameraRays = { ...cameraRays };
            delete updatedCameraRays[frame];

            return {
                ...state,
                canvas: {
                    ...state.canvas,
                    cameraRays: updatedCameraRays,
                },
            };
        }
        case AnnotationActionTypes.UPDATE_ANNOTATIONS_SUCCESS: {
            const {
                history, states: updatedStates,
            } = action.payload;
            const { states: prevStates } = state.annotations;
            const nextStates = [...prevStates];

            const clientIDs = prevStates.map((prevState: ObjectState): number => prevState.clientID!);
            for (const updatedState of updatedStates) {
                const index = clientIDs.indexOf(updatedState.clientID);
                if (index !== -1) {
                    nextStates[index] = updatedState;
                }
            }
            const [minZ, maxZ] = computeZRange(nextStates);
            const hiddenZLayers = state.annotations.zLayer.hiddenByFrame.get(state.player.frame.number) ||
                new Set<number>();
            const selectedStatesID = sanitizeSelectedObjectIDs(
                nextStates,
                state.annotations.selectedStatesID,
                hiddenZLayers,
                state.annotations.selectedStatesID,
            );

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    zLayer: {
                        ...state.annotations.zLayer,
                        min: minZ,
                        max: maxZ,
                    },
                    states: nextStates,
                    selectedStatesID,
                    renderData: getAnnotationsRenderData(nextStates, state.annotations.filters),
                    history,
                },
            };
        }
        case AnnotationActionTypes.RESET_ANNOTATIONS_GROUP: {
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    resetGroupFlag: true,
                },
            };
        }
        case AnnotationActionTypes.GROUP_ANNOTATIONS: {
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    resetGroupFlag: false,
                },
            };
        }
        case AnnotationActionTypes.ACTIVATE_OBJECT: {
            const { activatedStateID, activatedElementID, activatedAttributeID } = action.payload;
            const {
                canvas: { activeControl, instance },
                annotations: { highlightedConflict, states },
            } = state;

            const objectDoesNotExist = activatedStateID !== null &&
                !states.some((_state) => _state.clientID === activatedStateID);
            const canvasIsNotReady = (instance as Canvas | Canvas3d)
                .mode() !== CanvasMode.IDLE || activeControl !== ActiveControl.CURSOR;

            if (objectDoesNotExist || canvasIsNotReady || highlightedConflict) {
                return state;
            }

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    activatedStateID,
                    activatedElementID,
                    activatedAttributeID,
                },
            };
        }
        case AnnotationActionTypes.SELECT_OBJECTS: {
            const { selectedStatesID: requestedStatesID, history } = action.payload;
            const hiddenZLayers = state.annotations.zLayer.hiddenByFrame.get(state.player.frame.number) ||
                new Set<number>();
            const selectedStatesID = sanitizeSelectedObjectIDs(
                state.annotations.states,
                requestedStatesID,
                hiddenZLayers,
                state.annotations.selectedStatesID,
            );
            const closeSelectionContextMenu = !selectedStatesID.length &&
                state.canvas.contextMenu.type === ContextMenuType.CANVAS_SELECTION &&
                state.canvas.contextMenu.visible;
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    selectedStatesID,
                    ...(selectedStatesID.length ? {
                        activatedStateID: null,
                        activatedElementID: null,
                        activatedAttributeID: null,
                    } : {}),
                    ...(history ? { history } : {}),
                },
                ...(closeSelectionContextMenu ? {
                    canvas: {
                        ...state.canvas,
                        contextMenu: {
                            ...state.canvas.contextMenu,
                            visible: false,
                        },
                    },
                } : {}),
            };
        }
        case AnnotationActionTypes.REMOVE_OBJECT: {
            const { objectState, force } = action.payload;
            return {
                ...state,
                remove: {
                    ...state.remove,
                    objectState,
                    force,
                },
            };
        }
        case AnnotationActionTypes.UPDATE_EDITED_STATE: {
            const { objectState } = action.payload;
            return {
                ...state,
                editing: {
                    ...state.editing,
                    objectState,
                },
            };
        }
        case AnnotationActionTypes.HIDE_ACTIVE_OBJECT: {
            const { hide } = action.payload;
            return {
                ...state,
                canvas: {
                    ...state.canvas,
                    activeObjectHidden: hide,
                },
            };
        }
        case AnnotationActionTypes.REMOVE_OBJECT_SUCCESS: {
            const { objectState, history } = action.payload;
            const contextMenuClientID = state.canvas.contextMenu.clientID;
            const contextMenuVisible = state.canvas.contextMenu.visible;
            const nextStates = state.annotations.states.filter(
                (_objectState: ObjectState) => _objectState.clientID !== objectState.clientID,
            );

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    history,
                    activatedStateID: null,
                    selectedStatesID: state.annotations.selectedStatesID.filter(
                        (clientID: number): boolean => clientID !== objectState.clientID,
                    ),
                    states: nextStates,
                    renderData: getAnnotationsRenderData(nextStates, state.annotations.filters),
                },
                canvas: {
                    ...state.canvas,
                    contextMenu: {
                        ...state.canvas.contextMenu,
                        clientID: objectState.clientID === contextMenuClientID ? null : contextMenuClientID,
                        visible: objectState.clientID === contextMenuClientID ? false : contextMenuVisible,
                    },
                },
                remove: {
                    objectState: null,
                    force: false,
                },
            };
        }
        case AnnotationActionTypes.REMOVE_OBJECT_FAILED: {
            return {
                ...state,
                remove: {
                    objectState: null,
                    force: false,
                },
            };
        }
        case AnnotationActionTypes.PASTE_SHAPE: {
            const { activeControl } = action.payload;

            return {
                ...state,
                canvas: {
                    ...state.canvas,
                    activeControl,
                    contextMenu: {
                        ...defaultState.canvas.contextMenu,
                    },
                },
                annotations: {
                    ...state.annotations,
                    activatedStateID: null,
                },
            };
        }
        case AnnotationActionTypes.COPY_SHAPE: {
            const { objectState } = action.payload;

            return {
                ...state,
                drawing: {
                    ...state.drawing,
                    activeInitialState: objectState,
                    // single-shape copy clears any multi-selection clipboard
                    copiedStates: undefined,
                },
            };
        }
        case AnnotationActionTypes.COPY_SELECTION: {
            const { copiedStates } = action.payload;

            return {
                ...state,
                drawing: {
                    ...state.drawing,
                    copiedStates,
                },
            };
        }
        case AnnotationActionTypes.PROPAGATE_OBJECT_SUCCESS: {
            const { history } = action.payload;
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    history,
                },
            };
        }
        case AnnotationActionTypes.SWITCH_PROPAGATE_VISIBILITY: {
            const { visible } = action.payload;
            return {
                ...state,
                propagate: {
                    visible,
                },
            };
        }
        case AnnotationActionTypes.SWITCH_SIMPLIFY_VISIBILITY: {
            const { objectState, originalPoints } = action.payload;
            return {
                ...state,
                simplify: {
                    objectState,
                    originalPoints,
                },
            };
        }
        case AnnotationActionTypes.SWITCH_SHOWING_STATISTICS: {
            const { visible } = action.payload;

            return {
                ...state,
                statistics: {
                    ...state.statistics,
                    visible,
                },
            };
        }
        case AnnotationActionTypes.SWITCH_SHOWING_FILTERS: {
            const { visible } = action.payload;

            return {
                ...state,
                filtersPanelVisible: visible,
            };
        }
        case AnnotationActionTypes.COLLECT_STATISTICS: {
            return {
                ...state,
                statistics: {
                    ...state.statistics,
                    collecting: true,
                },
            };
        }
        case AnnotationActionTypes.COLLECT_STATISTICS_SUCCESS: {
            const { data } = action.payload;
            return {
                ...state,
                statistics: {
                    ...state.statistics,
                    collecting: false,
                    data,
                },
            };
        }
        case AnnotationActionTypes.COLLECT_STATISTICS_FAILED: {
            return {
                ...state,
                statistics: {
                    ...state.statistics,
                    collecting: false,
                    data: null,
                },
            };
        }
        case AnnotationActionTypes.UPLOAD_JOB_ANNOTATIONS: {
            const { job, loader } = action.payload;
            const { loads } = state.activities;
            loads[job.id] = job.id in loads ? loads[job.id] : loader.name;

            return {
                ...state,
                activities: {
                    ...state.activities,
                    loads: {
                        ...loads,
                    },
                },
            };
        }
        case AnnotationActionTypes.UPLOAD_JOB_ANNOTATIONS_FAILED: {
            const { job } = action.payload;
            const { loads } = state.activities;

            delete loads[job.id];

            return {
                ...state,
                activities: {
                    ...state.activities,
                    loads: {
                        ...loads,
                    },
                },
            };
        }
        case AnnotationActionTypes.UPLOAD_JOB_ANNOTATIONS_SUCCESS: {
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    history: { undo: [], redo: [] },
                    states: [],
                    renderData: getAnnotationsRenderData([], state.annotations.filters),
                    activatedStateID: null,
                    activatedElementID: null,
                    activatedAttributeID: null,
                    highlightedConflict: null,
                    collapsed: {},
                },
            };
        }
        case AnnotationActionTypes.REMOVE_JOB_ANNOTATIONS_SUCCESS: {
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    activatedStateID: null,
                    collapsed: {},
                },
            };
        }
        case AnnotationActionTypes.UPDATE_CANVAS_CONTEXT_MENU: {
            const {
                visible, left, top, type, pointID,
            } = action.payload;

            const { activatedElementID, activatedStateID } = state.annotations;

            return {
                ...state,
                canvas: {
                    ...state.canvas,
                    contextMenu: {
                        ...state.canvas.contextMenu,
                        visible,
                        left,
                        top,
                        type,
                        pointID,
                        clientID: Number.isInteger(activatedElementID) ? activatedElementID : activatedStateID,
                        parentID: Number.isInteger(activatedElementID) ? activatedStateID : null,
                    },
                },
            };
        }
        case ReviewActionTypes.MOVE_ISSUE_SUCCESS:
        case ReviewActionTypes.ISSUE_MOVE_REPLAYED:
        case ReviewActionTypes.REMOVE_ISSUE_SUCCESS:
            return {
                ...state,
                annotations: { ...state.annotations, history: action.payload.history },
            };
        case AnnotationActionTypes.UPDATE_CANVAS_HISTORY: {
            const { source, undoAction, redoAction } = action.payload;
            return {
                ...state,
                canvas: {
                    ...state.canvas,
                    history: { source, undoAction, redoAction },
                },
            };
        }
        case AnnotationActionTypes.UPDATE_BRUSH_TOOLS_CONFIG: {
            return {
                ...state,
                canvas: {
                    ...state.canvas,
                    brushTools: {
                        ...state.canvas.brushTools,
                        ...action.payload,
                    },
                },
            };
        }
        case AnnotationActionTypes.FETCH_ANNOTATIONS_SUCCESS: {
            const { activatedStateID } = state.annotations;
            const { states, history } = action.payload;
            const [minZ, maxZ] = computeZRange(states);
            const currentZLayer = state.annotations.initialized ? state.annotations.zLayer.cur : maxZ;
            const hiddenZLayers = state.annotations.zLayer.hiddenByFrame.get(state.player.frame.number) ||
                new Set<number>();
            // An annotation refresh may remove selected objects (for example, when undoing a paste).
            // Do not leave stale IDs that would keep regular canvas hover interaction disabled.
            const selectedStatesID = sanitizeSelectedObjectIDs(
                states,
                state.annotations.selectedStatesID,
                hiddenZLayers,
                state.annotations.selectedStatesID,
            );

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    activatedStateID: updateActivatedStateID(states, activatedStateID),
                    selectedStatesID,
                    states,
                    renderData: getAnnotationsRenderData(states, state.annotations.filters),
                    history,
                    initialized: true,
                    zLayer: {
                        ...state.annotations.zLayer,
                        min: minZ,
                        max: maxZ,
                        cur: currentZLayer,
                    },
                },
            };
        }
        case AnnotationActionTypes.FETCH_ANNOTATIONS_FAILED: {
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    initialized: true,
                },
            };
        }
        case AnnotationActionTypes.CHANGE_ANNOTATIONS_FILTERS: {
            const { filters } = action.payload;
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    filters,
                    renderData: getAnnotationsRenderData(state.annotations.states, filters),
                },
            };
        }
        case AnnotationActionTypes.SWITCH_Z_LAYER: {
            const { cur } = action.payload;
            const frame = state.player.frame.number;
            const hiddenByFrame = new Map(state.annotations.zLayer.hiddenByFrame);
            const nextHidden = new Set<number>(hiddenByFrame.get(frame));
            nextHidden.delete(cur);
            hiddenByFrame.set(frame, nextHidden);

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    zLayer: {
                        ...state.annotations.zLayer,
                        cur,
                        hiddenByFrame,
                    },
                },
            };
        }
        case AnnotationActionTypes.SHOW_Z_LAYERS: {
            const shownLayers = new Set<number>(action.payload.zOrders);
            if (!shownLayers.size) {
                return state;
            }
            const frame = state.player.frame.number;
            const hiddenByFrame = new Map(state.annotations.zLayer.hiddenByFrame);
            const nextHidden = new Set<number>(hiddenByFrame.get(frame));
            shownLayers.forEach((zOrder: number): void => {
                nextHidden.delete(zOrder);
            });
            hiddenByFrame.set(frame, nextHidden);

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    zLayer: {
                        ...state.annotations.zLayer,
                        hiddenByFrame,
                    },
                },
            };
        }
        case AnnotationActionTypes.TOGGLE_Z_LAYERS_VISIBILITY: {
            const { zOrders } = action.payload;
            if (!zOrders.length) {
                return state;
            }

            const frame = state.player.frame.number;
            const hiddenByFrame = new Map(state.annotations.zLayer.hiddenByFrame);
            const currentFrameHidden = hiddenByFrame.get(frame) || new Set<number>();
            const affectedLayers = new Set<number>(zOrders);
            const willBeHidden = !currentFrameHidden.has(zOrders[0]);
            const activatedState = state.annotations.states.find((objectState: ObjectState): boolean => (
                objectState.clientID === state.annotations.activatedStateID
            ));
            const deactivateState = willBeHidden && activatedState && affectedLayers.has(activatedState.zOrder);
            const nextHidden = new Set(currentFrameHidden);
            zOrders.forEach((zOrder: number): void => {
                if (willBeHidden) {
                    nextHidden.add(zOrder);
                } else {
                    nextHidden.delete(zOrder);
                }
            });
            hiddenByFrame.set(frame, nextHidden);

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    activatedStateID: deactivateState ?
                        null : state.annotations.activatedStateID,
                    zLayer: {
                        ...state.annotations.zLayer,
                        hiddenByFrame,
                    },
                },
            };
        }
        case AnnotationActionTypes.INTERACT_WITH_CANVAS: {
            const { activeInteractor, activeLabelID, activeInteractorParameters } = action.payload;
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    activatedStateID: null,
                },
                drawing: {
                    ...state.drawing,
                    activeInteractor,
                    activeInteractorParameters: _.cloneDeep(activeInteractorParameters),
                    activeLabelID,
                },
                canvas: {
                    ...state.canvas,
                    activeControl: activeInteractor.kind.startsWith('opencv') ?
                        ActiveControl.OPENCV_TOOLS :
                        ActiveControl.AI_TOOLS,
                },
            };
        }
        case AnnotationActionTypes.SET_FORCE_EXIT_ANNOTATION_PAGE_FLAG: {
            const { forceExit } = action.payload;
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    saving: {
                        ...state.annotations.saving,
                        forceExit,
                    },
                },
            };
        }
        case AnnotationActionTypes.CHANGE_WORKSPACE: {
            const { workspace } = action.payload;
            if (state.canvas.activeControl !== ActiveControl.CURSOR && state.workspace !== Workspace.SINGLE_SHAPE) {
                return state;
            }
            const nextStates = state.annotations.states.filter((_state) => !_state.isGroundTruth);

            return {
                ...state,
                workspace,
                annotations: {
                    ...state.annotations,
                    states: nextStates,
                    renderData: getAnnotationsRenderData(nextStates, state.annotations.filters),
                    activatedStateID: null,
                    activatedAttributeID: null,
                    highlightedConflict: null,
                },
                canvas: {
                    ...state.canvas,
                    activeControl: ActiveControl.CURSOR,
                },
            };
        }
        case AnnotationActionTypes.RESET_CANVAS: {
            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    selectedStatesID: [],
                },
                canvas: {
                    ...state.canvas,
                    activeControl: ActiveControl.CURSOR,
                },
            };
        }
        case AnnotationActionTypes.SWITCH_NAVIGATION_BLOCKED: {
            return {
                ...state,
                player: {
                    ...state.player,
                    navigationBlocked: action.payload.navigationBlocked,
                },
            };
        }
        case AnnotationActionTypes.SET_NAVIGATION_TYPE: {
            return {
                ...state,
                player: {
                    ...state.player,
                    navigationType: action.payload.navigationType,
                },
            };
        }
        case AnnotationActionTypes.DELETE_FRAME_SUCCESS:
        case AnnotationActionTypes.RESTORE_FRAME_SUCCESS: {
            const { data } = action.payload;

            return {
                ...state,
                player: {
                    ...state.player,
                    frame: {
                        ...state.player.frame,
                        data,
                    },
                },
            };
        }
        case AnnotationActionTypes.HIGHLIGHT_CONFLICT: {
            const { conflict } = action.payload;
            // Hovering over a 3D conflict must not activate a cuboid and move the cameras.
            if (conflict && state.job.instance.dimension !== DimensionType.DIMENSION_3D) {
                const { annotationConflicts: [mainConflict] } = conflict;

                // object may be hidden using annotations filter
                // it is not guaranteed to be visible
                const conflictObject = state.annotations.states
                    .find((_state) => (
                        _state.serverID === mainConflict.serverID &&
                        _state.objectType === mainConflict.type
                    ));

                return {
                    ...state,
                    annotations: {
                        ...state.annotations,
                        highlightedConflict: conflict,
                        activatedStateID: conflictObject?.clientID || null,
                        activatedElementID: null,
                        activatedAttributeID: null,
                    },
                };
            }

            return {
                ...state,
                annotations: {
                    ...state.annotations,
                    highlightedConflict: conflict,
                },
            };
        }
        case AnnotationActionTypes.CLOSE_JOB:
        case AuthActionTypes.LOGOUT_SUCCESS: {
            return defaultState;
        }
        default: {
            return state;
        }
    }
};
