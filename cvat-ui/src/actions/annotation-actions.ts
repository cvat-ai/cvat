// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { AnyAction, Store } from 'redux';
import {
    ActionWithPayload, createAction, ThunkAction, ThunkDispatch,
} from 'utils/redux';
import { canRemoveAnnotations, canReplayHistoryAction, isAbleToChangeFrame } from 'utils/annotation';
import getHiddenZLayers from 'utils/get-hidden-z-layers';
import { getRelatedImageMetadata } from 'utils/related-image-calibrations';
import { cameraRayFromImagePoint, CanvasMode as Canvas3DMode } from 'cvat-canvas3d-wrapper';
import {
    RectDrawingMethod, CuboidDrawingMethod, Canvas, CanvasMode as Canvas2DMode, CanvasHistorySource,
    finalizePastedShapePoints,
} from 'cvat-canvas-wrapper';
import {
    getCore, MLModel, JobType, Job, QualityConflict,
    ObjectState, ObjectType, ShapeType, JobState, JobValidationLayout,
    DimensionType, Source, AudioIntervalState, HistoryActions, SerializedData,
} from 'cvat-core-wrapper';
import logger, { EventScope } from 'cvat-logger';
import { getCVATStore } from 'cvat-store';
import changeObjectOrientation from 'utils/change-object-orientation';
import { sanitizeSelectedObjectIDs } from 'utils/multi-selection';

import {
    ActiveControl,
    CombinedState,
    ContextMenuType,
    FrameSpeed,
    NavigationType,
    OpenCVTool,
    Rotation,
    Workspace,
    isMultiSelectionSupported,
} from 'reducers';
import { updateJobAsync } from './jobs-actions';
import { loadAudioDataAsync } from './audio-actions';
import { reviewActions } from './review-actions';

interface AnnotationsParameters {
    filters: object[];
    frame: number;
    showAllInterpolationTracks: boolean;
    showGroundTruth: boolean;
    jobInstance: Job;
    groundTruthInstance: Job | null;
    validationLayout: JobValidationLayout | null;
    workspace: Workspace;
}

const cvat = getCore();
let store: null | Store<CombinedState> = null;
let nextCameraRayID = 0;

function getStore(): Store<CombinedState> {
    if (store === null) {
        store = getCVATStore();
    }
    return store;
}

export function receiveAnnotationsParameters(): AnnotationsParameters {
    const state: CombinedState = getStore().getState();
    const {
        annotation: {
            annotations: { filters },
            player: {
                frame: { number: frame },
            },
            job: { instance: jobInstance, groundTruthInfo: { groundTruthInstance, validationLayout } },
            workspace,
        },
        settings: {
            workspace: { showAllInterpolationTracks },
            shapes: { showGroundTruth },
        },
    } = state;

    return {
        filters,
        frame,
        jobInstance: jobInstance as Job,
        groundTruthInstance,
        validationLayout,
        showAllInterpolationTracks,
        showGroundTruth,
        workspace,
    };
}

export enum AnnotationActionTypes {
    GET_JOB = 'GET_JOB',
    GET_JOB_SUCCESS = 'GET_JOB_SUCCESS',
    GET_JOB_FAILED = 'GET_JOB_FAILED',
    GET_QUALITY_CONFLICTS_FAILED = 'GET_QUALITY_CONFLICTS_FAILED',
    UPDATE_JOB_SUCCESS = 'UPDATE_CURRENT_SUCCESS',
    CLOSE_JOB = 'CLOSE_JOB',
    CHANGE_FRAME = 'CHANGE_FRAME',
    CHANGE_FRAME_SUCCESS = 'CHANGE_FRAME_SUCCESS',
    CHANGE_FRAME_FAILED = 'CHANGE_FRAME_FAILED',
    SAVE_ANNOTATIONS = 'SAVE_ANNOTATIONS',
    SAVE_ANNOTATIONS_SUCCESS = 'SAVE_ANNOTATIONS_SUCCESS',
    SAVE_ANNOTATIONS_FAILED = 'SAVE_ANNOTATIONS_FAILED',
    SWITCH_PLAY = 'SWITCH_PLAY',
    CONFIRM_CANVAS_READY = 'CONFIRM_CANVAS_READY',
    UPDATE_CACHED_CHUNKS = 'UPDATE_CACHED_CHUNKS',

    UPDATE_ACTIVE_CONTROL = 'UPDATE_ACTIVE_CONTROL',
    UPDATE_CAMERA_RAYS = 'UPDATE_CAMERA_RAYS',
    REMOVE_CAMERA_RAY = 'REMOVE_CAMERA_RAY',
    CLEAR_CONTEXT_IMAGE_CAMERA_RAYS = 'CLEAR_CONTEXT_IMAGE_CAMERA_RAYS',
    CLEAR_CURRENT_FRAME_CAMERA_RAYS = 'CLEAR_CURRENT_FRAME_CAMERA_RAYS',

    COPY_SHAPE = 'COPY_SHAPE',
    PASTE_SHAPE = 'PASTE_SHAPE',
    REPEAT_DRAW_SHAPE = 'REPEAT_DRAW_SHAPE',
    RESET_CANVAS = 'RESET_CANVAS',
    REMEMBER_OBJECT = 'REMEMBER_OBJECT',
    UPDATE_ANNOTATIONS_SUCCESS = 'UPDATE_ANNOTATIONS_SUCCESS',
    UPDATE_ANNOTATIONS_FAILED = 'UPDATE_ANNOTATIONS_FAILED',
    CREATE_ANNOTATIONS_FAILED = 'CREATE_ANNOTATIONS_FAILED',
    MERGE_ANNOTATIONS_FAILED = 'MERGE_ANNOTATIONS_FAILED',
    RESET_ANNOTATIONS_GROUP = 'RESET_ANNOTATIONS_GROUP',
    GROUP_ANNOTATIONS = 'GROUP_ANNOTATIONS',
    GROUP_ANNOTATIONS_FAILED = 'GROUP_ANNOTATIONS_FAILED',
    JOIN_ANNOTATIONS_FAILED = 'JOIN_ANNOTATIONS_FAILED',
    SLICE_ANNOTATIONS_FAILED = 'SLICE_ANNOTATIONS_FAILED',
    SPLIT_ANNOTATIONS_FAILED = 'SPLIT_ANNOTATIONS_FAILED',
    COLLAPSE_SIDEBAR = 'COLLAPSE_SIDEBAR',
    COLLAPSE_APPEARANCE = 'COLLAPSE_APPEARANCE',
    COLLAPSE_OBJECT_ITEMS = 'COLLAPSE_OBJECT_ITEMS',
    ACTIVATE_OBJECT = 'ACTIVATE_OBJECT',
    SELECT_OBJECTS = 'SELECT_OBJECTS',
    COPY_SELECTION = 'COPY_SELECTION',
    UPDATE_EDITED_STATE = 'UPDATE_EDITED_STATE',
    HIDE_ACTIVE_OBJECT = 'HIDE_ACTIVE_OBJECT',
    REMOVE_OBJECT = 'REMOVE_OBJECT',
    REMOVE_OBJECT_SUCCESS = 'REMOVE_OBJECT_SUCCESS',
    REMOVE_OBJECT_FAILED = 'REMOVE_OBJECT_FAILED',
    PROPAGATE_OBJECT_SUCCESS = 'PROPAGATE_OBJECT_SUCCESS',
    PROPAGATE_OBJECT_FAILED = 'PROPAGATE_OBJECT_FAILED',
    SWITCH_PROPAGATE_VISIBILITY = 'SWITCH_PROPAGATE_VISIBILITY',
    SWITCH_SIMPLIFY_VISIBILITY = 'SWITCH_SIMPLIFY_VISIBILITY',
    SWITCH_SHOWING_STATISTICS = 'SWITCH_SHOWING_STATISTICS',
    SWITCH_SHOWING_FILTERS = 'SWITCH_SHOWING_FILTERS',
    COLLECT_STATISTICS = 'COLLECT_STATISTICS',
    COLLECT_STATISTICS_SUCCESS = 'COLLECT_STATISTICS_SUCCESS',
    COLLECT_STATISTICS_FAILED = 'COLLECT_STATISTICS_FAILED',
    UPLOAD_JOB_ANNOTATIONS = 'UPLOAD_JOB_ANNOTATIONS',
    UPLOAD_JOB_ANNOTATIONS_SUCCESS = 'UPLOAD_JOB_ANNOTATIONS_SUCCESS',
    UPLOAD_JOB_ANNOTATIONS_FAILED = 'UPLOAD_JOB_ANNOTATIONS_FAILED',
    REMOVE_JOB_ANNOTATIONS_SUCCESS = 'REMOVE_JOB_ANNOTATIONS_SUCCESS',
    REMOVE_JOB_ANNOTATIONS_FAILED = 'REMOVE_JOB_ANNOTATIONS_FAILED',
    UPDATE_CANVAS_CONTEXT_MENU = 'UPDATE_CANVAS_CONTEXT_MENU',
    UPDATE_CANVAS_HISTORY = 'UPDATE_CANVAS_HISTORY',
    UNDO_ACTION_FAILED = 'UNDO_ACTION_FAILED',
    REDO_ACTION_FAILED = 'REDO_ACTION_FAILED',
    CHANGE_ANNOTATIONS_FILTERS = 'CHANGE_ANNOTATIONS_FILTERS',
    CHANGE_SHOW_SEARCH_FRAMES_MODAL = 'CHANGE_SHOW_SEARCH_FRAMES_MODAL',
    FETCH_ANNOTATIONS_SUCCESS = 'FETCH_ANNOTATIONS_SUCCESS',
    FETCH_ANNOTATIONS_FAILED = 'FETCH_ANNOTATIONS_FAILED',
    ROTATE_FRAME = 'ROTATE_FRAME',
    SWITCH_Z_LAYER = 'SWITCH_Z_LAYER',
    SHOW_Z_LAYERS = 'SHOW_Z_LAYERS',
    TOGGLE_Z_LAYERS_VISIBILITY = 'TOGGLE_Z_LAYERS_VISIBILITY',
    SEARCH_ANNOTATIONS_FAILED = 'SEARCH_ANNOTATIONS_FAILED',
    SEARCH_CHAPTERS_FAILED = 'SEARCH_CHAPTERS_FAILED',
    CHANGE_WORKSPACE = 'CHANGE_WORKSPACE',
    SAVE_LOGS_SUCCESS = 'SAVE_LOGS_SUCCESS',
    SAVE_LOGS_FAILED = 'SAVE_LOGS_FAILED',
    INTERACT_WITH_CANVAS = 'INTERACT_WITH_CANVAS',
    GET_DATA_FAILED = 'GET_DATA_FAILED',
    CANVAS_ERROR_OCCURRED = 'CANVAS_ERROR_OCCURRED',
    SET_FORCE_EXIT_ANNOTATION_PAGE_FLAG = 'SET_FORCE_EXIT_ANNOTATION_PAGE_FLAG',
    SWITCH_NAVIGATION_BLOCKED = 'SWITCH_NAVIGATION_BLOCKED',
    SET_NAVIGATION_TYPE = 'SET_NAVIGATION_TYPE',
    DELETE_FRAME = 'DELETE_FRAME',
    DELETE_FRAME_SUCCESS = 'DELETE_FRAME_SUCCESS',
    DELETE_FRAME_FAILED = 'DELETE_FRAME_FAILED',
    RESTORE_FRAME = 'RESTORE_FRAME',
    RESTORE_FRAME_SUCCESS = 'RESTORE_FRAME_SUCCESS',
    RESTORE_FRAME_FAILED = 'RESTORE_FRAME_FAILED',
    UPDATE_BRUSH_TOOLS_CONFIG = 'UPDATE_BRUSH_TOOLS_CONFIG',
    HIGHLIGHT_CONFLICT = 'HIGHLIGHT_CONFCLICT',
    HOVERED_CHAPTER = 'HOVERED_CHAPTER',
}

export enum AnnotationSource {
    DRAW_SIMPLIFIED_POLY = 'draw_simplified_poly',
    OTHER = 'other',
}

export function setHoveredChapter(id: number | null): AnyAction {
    return {
        type: AnnotationActionTypes.HOVERED_CHAPTER,
        payload: {
            id,
        },
    };
}

export function saveLogsAsync(): ThunkAction {
    return async (dispatch: ThunkDispatch) => {
        try {
            await logger.save();
            dispatch({
                type: AnnotationActionTypes.SAVE_LOGS_SUCCESS,
                payload: {},
            });
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.SAVE_LOGS_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function changeWorkspace(workspace: Workspace): AnyAction {
    return {
        type: AnnotationActionTypes.CHANGE_WORKSPACE,
        payload: {
            workspace,
        },
    };
}

export function getDataFailed(error: Error): AnyAction {
    return {
        type: AnnotationActionTypes.GET_DATA_FAILED,
        payload: {
            error,
        },
    };
}

export function canvasErrorOccurred(error: Error): AnyAction {
    return {
        type: AnnotationActionTypes.CANVAS_ERROR_OCCURRED,
        payload: {
            error,
        },
    };
}

export function toggleZLayersVisibility(zOrders: number[]): AnyAction {
    return {
        type: AnnotationActionTypes.TOGGLE_Z_LAYERS_VISIBILITY,
        payload: {
            zOrders,
        },
    };
}

export function switchZLayer(cur: number): AnyAction {
    return {
        type: AnnotationActionTypes.SWITCH_Z_LAYER,
        payload: {
            cur,
        },
    };
}

export function showZLayers(zOrders: number[]): AnyAction {
    return {
        type: AnnotationActionTypes.SHOW_Z_LAYERS,
        payload: {
            zOrders,
        },
    };
}

export function highlightConflict(conflict: QualityConflict | null): AnyAction {
    return {
        type: AnnotationActionTypes.HIGHLIGHT_CONFLICT,
        payload: {
            conflict,
        },
    };
}

function presentStatesAsGroundTruth(states: ObjectState[]): ObjectState[] {
    return states.map((state: ObjectState) => new Proxy(state, {
        get(_state, prop) {
            if (prop === 'source') {
                return Source.GT;
            }

            if (prop === 'isGroundTruth') {
                return true;
            }

            return Reflect.get(_state, prop);
        },
        set(_state, prop, value) {
            if (prop === 'source') {
                return true;
            }

            return Reflect.set(_state, prop, value);
        },
    }));
}

const userUnlockedInReviewMode = new Set<number>();

function lockStatesForReviewWorkspace(states: ObjectState[]): ObjectState[] {
    return states.map((state: ObjectState) => new Proxy(state, {
        get(target, prop) {
            if (prop === 'lock') {
                if (target.isGroundTruth) {
                    return true;
                }

                // If user explicitly unlocked this object, return actual lock state
                if (userUnlockedInReviewMode.has(target.clientID as number)) {
                    return Reflect.get(target, prop);
                }
                return true;
            }
            return Reflect.get(target, prop);
        },
        set(target, prop, value) {
            if (prop === 'lock') {
                if (target.isGroundTruth) {
                    return Reflect.set(target, prop, true);
                }

                if (!value) {
                    userUnlockedInReviewMode.add(target.clientID as number);
                } else {
                    userUnlockedInReviewMode.delete(target.clientID as number);
                }
            }
            return Reflect.set(target, prop, value);
        },
    }));
}

async function fetchAnnotations(predefinedFrame?: number): Promise<{
    states: CombinedState['annotation']['annotations']['states'];
    intervals: AudioIntervalState[];
    history: CombinedState['annotation']['annotations']['history'];
}> {
    const {
        filters, frame, showAllInterpolationTracks, jobInstance,
        showGroundTruth, groundTruthInstance, validationLayout,
        workspace,
    } = receiveAnnotationsParameters();

    const fetchFrame = typeof predefinedFrame === 'undefined' ? frame : predefinedFrame;
    let states = await jobInstance.annotations.get(fetchFrame, showAllInterpolationTracks, filters);

    if (jobInstance.type !== JobType.GROUND_TRUTH && showGroundTruth && groundTruthInstance) {
        let gtFrame: number | null = fetchFrame;

        if (validationLayout) {
            gtFrame = await validationLayout.getRealFrame(gtFrame);
        }

        if (gtFrame !== null) {
            let gtStates = await groundTruthInstance.annotations.get(gtFrame, showAllInterpolationTracks, filters);

            if (workspace === Workspace.REVIEW) {
                gtStates = presentStatesAsGroundTruth(gtStates);
            }

            states.push(...gtStates);
        }
    }

    if (workspace === Workspace.REVIEW) {
        states = lockStatesForReviewWorkspace(states);
    }

    const intervals = jobInstance.dimension === DimensionType.DIMENSION_1D ?
        await jobInstance.annotations.intervals(filters) : [];
    const history = await jobInstance.actions.get();

    return {
        states,
        intervals,
        history,
    };
}

export function fetchAnnotationsAsync(): ThunkAction {
    return async (dispatch: ThunkDispatch, getState): Promise<void> => {
        const { loadRequest } = getState().annotation.job;

        try {
            const { states, intervals, history } = await fetchAnnotations();
            if (getState().annotation.job.loadRequest !== loadRequest) return;

            await dispatch({
                type: AnnotationActionTypes.FETCH_ANNOTATIONS_SUCCESS,
                payload: {
                    states,
                    intervals,
                    history,
                },
            });
        } catch (error) {
            if (getState().annotation.job.loadRequest !== loadRequest) return;

            dispatch({
                type: AnnotationActionTypes.FETCH_ANNOTATIONS_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function changeAnnotationsFilters(filters: object[]): AnyAction {
    return {
        type: AnnotationActionTypes.CHANGE_ANNOTATIONS_FILTERS,
        payload: { filters },
    };
}

export function updateCanvasContextMenu(
    visible: boolean,
    left: number,
    top: number,
    pointID: number | null = null,
    type?: ContextMenuType,
): AnyAction {
    return {
        type: AnnotationActionTypes.UPDATE_CANVAS_CONTEXT_MENU,
        payload: {
            visible,
            left,
            top,
            type,
            pointID,
        },
    };
}

export function updateCanvasHistory(
    source: CanvasHistorySource,
    undoAction?: string,
    redoAction?: string,
): AnyAction {
    return {
        type: AnnotationActionTypes.UPDATE_CANVAS_HISTORY,
        payload: { source, undoAction, redoAction },
    };
}

export function updateCanvasBrushTools(config: {
    visible?: boolean, left?: number, top?: number
}): AnyAction {
    return {
        type: AnnotationActionTypes.UPDATE_BRUSH_TOOLS_CONFIG,
        payload: config,
    };
}

export function removeAnnotationsAsync(
    startFrame: number | undefined, stopFrame: number | undefined, delTrackKeyframesOnly: boolean,
): ThunkAction {
    return async (dispatch: ThunkDispatch, getState: () => CombinedState): Promise<void> => {
        try {
            const { jobInstance } = receiveAnnotationsParameters();
            await jobInstance.annotations.clear({
                reload: false,
                from: startFrame,
                to: stopFrame,
                delTrackKeyframesOnly,
            });
            await jobInstance.actions.clear();
            dispatch(fetchAnnotationsAsync());

            const state = getState();
            if (!state.annotation.job.groundTruthInfo.groundTruthInstance) {
                getCore().config.globalObjectsCounter = 0;
            }

            dispatch({
                type: AnnotationActionTypes.REMOVE_JOB_ANNOTATIONS_SUCCESS,
                payload: {},
            });
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.REMOVE_JOB_ANNOTATIONS_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function collectStatisticsAsync(sessionInstance: NonNullable<CombinedState['annotation']['job']['instance']>): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        try {
            dispatch({
                type: AnnotationActionTypes.COLLECT_STATISTICS,
                payload: {},
            });

            const data = await sessionInstance.annotations.statistics();

            dispatch({
                type: AnnotationActionTypes.COLLECT_STATISTICS_SUCCESS,
                payload: {
                    data,
                },
            });
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.COLLECT_STATISTICS_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function showStatistics(visible: boolean): AnyAction {
    return {
        type: AnnotationActionTypes.SWITCH_SHOWING_STATISTICS,
        payload: {
            visible,
        },
    };
}
export function showFilters(visible: boolean): AnyAction {
    return {
        type: AnnotationActionTypes.SWITCH_SHOWING_FILTERS,
        payload: {
            visible,
        },
    };
}

export function switchPropagateVisibility(visible: boolean): AnyAction {
    return {
        type: AnnotationActionTypes.SWITCH_PROPAGATE_VISIBILITY,
        payload: { visible },
    };
}

export function switchSimplifyVisibility(clientID: number | null): AnyAction {
    const state = getStore().getState();
    const objectState = clientID !== null ?
        state.annotation.annotations.states.find((s: ObjectState) => s.clientID === clientID) || null :
        null;
    const originalPoints = objectState?.points ? [...objectState.points] : null;
    return {
        type: AnnotationActionTypes.SWITCH_SIMPLIFY_VISIBILITY,
        payload: { objectState, originalPoints },
    };
}

export function propagateObjectAsync(from: number, to: number): ThunkAction {
    return async (dispatch: ThunkDispatch, getState): Promise<void> => {
        const state = getState();
        const {
            job: {
                instance: sessionInstance,
                frameNumbers,
            },
            annotations: {
                activatedStateID,
                states: objectStates,
            },
        } = state.annotation;

        try {
            const objectState = objectStates.find((_state: any) => _state.clientID === activatedStateID);
            if (!objectState) {
                throw new Error('There is not an activated object state to be propagated');
            }

            if (!sessionInstance) {
                throw new Error('SessionInstance is not defined, propagation is not possible');
            }

            const states = cvat.utils.propagateShapes<ObjectState>([objectState], from, to, frameNumbers);
            if (states.length) {
                await sessionInstance.logger.log(EventScope.propagateObject, { count: states.length });
                await sessionInstance.annotations.put(states);
            }

            const history = await sessionInstance.actions.get();
            dispatch({
                type: AnnotationActionTypes.PROPAGATE_OBJECT_SUCCESS,
                payload: { history },
            });
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.PROPAGATE_OBJECT_FAILED,
                payload: { error },
            });
        }
    };
}

export function removeObjectAsync(objectState: ObjectState, force: boolean): ThunkAction {
    return async (dispatch, getState): Promise<void> => {
        const { annotation } = getState();
        if (!canRemoveAnnotations(annotation)) return;

        try {
            const { frame, jobInstance } = receiveAnnotationsParameters();
            const { selectedStatesID } = annotation.annotations;
            await jobInstance.logger.log(EventScope.deleteObject, { count: 1 });

            const objectIsSelected = selectedStatesID.includes(objectState.clientID as number);
            const removed = objectIsSelected ?
                (await jobInstance.annotations.removeBatch([objectState], force)).length > 0 :
                await objectState.delete(frame, force);
            const history = await jobInstance.actions.get();

            if (removed) {
                dispatch({
                    type: AnnotationActionTypes.REMOVE_OBJECT_SUCCESS,
                    payload: {
                        objectState,
                        history,
                    },
                });
            } else {
                throw new Error('Could not remove the locked object');
            }
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.REMOVE_OBJECT_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function removeObject(objectState: any, force: boolean): AnyAction {
    return {
        type: AnnotationActionTypes.REMOVE_OBJECT,
        payload: {
            objectState,
            force,
        },
    };
}

export function copyShape(objectState: any): AnyAction {
    const job = getStore().getState().annotation.job.instance;
    job?.logger.log(EventScope.copyObject, { count: 1 });

    return {
        type: AnnotationActionTypes.COPY_SHAPE,
        payload: {
            objectState,
        },
    };
}

export function selectObjects(selectedStatesID: number[]): AnyAction {
    return {
        type: AnnotationActionTypes.SELECT_OBJECTS,
        payload: {
            selectedStatesID,
        },
    };
}

export function selectObjectsAsync(requestedStatesID: number[]): ThunkAction {
    return async (dispatch: ThunkDispatch, getState): Promise<void> => {
        const state = getState();
        if (requestedStatesID.length && !isMultiSelectionSupported(state.annotation.workspace)) {
            return;
        }
        const {
            annotations: { selectedStatesID: previousSelection },
            job: { instance: jobInstance },
            player: { frame: { number: frame } },
        } = state.annotation;
        const selectedStatesID = sanitizeSelectedObjectIDs(
            state.annotation.annotations.states,
            requestedStatesID,
            getHiddenZLayers(state),
            previousSelection,
        );

        const selectionUnchanged = previousSelection.length === selectedStatesID.length &&
            previousSelection.every((clientID: number): boolean => selectedStatesID.includes(clientID));
        const selectionContextMenuVisible = state.annotation.canvas.contextMenu.visible &&
            state.annotation.canvas.contextMenu.type === ContextMenuType.CANVAS_SELECTION;
        if (selectionUnchanged && !selectionContextMenuVisible) {
            return;
        }

        let history;
        if (jobInstance && !selectionUnchanged) {
            await jobInstance.actions.recordSelection(previousSelection, selectedStatesID, frame);
            history = await jobInstance.actions.get();
        }

        const { instance: canvasInstance, activeControl } = getState().annotation.canvas;
        if (!selectionUnchanged && selectedStatesID.length && activeControl === ActiveControl.CURSOR &&
            canvasInstance instanceof Canvas && canvasInstance.mode() === Canvas2DMode.IDLE) {
            canvasInstance.selectObjects({ enabled: true });
            dispatch({
                type: AnnotationActionTypes.UPDATE_ACTIVE_CONTROL,
                payload: { activeControl: ActiveControl.SELECT },
            });
        }

        dispatch({
            type: AnnotationActionTypes.SELECT_OBJECTS,
            payload: { selectedStatesID, history },
        });
    };
}

function snapshotSelectionState(state: ObjectState): SerializedData {
    const serialized = state.serialize();
    return {
        ...serialized,
        source: Source.MANUAL,
        attributes: { ...serialized.attributes },
        descriptions: [...(serialized.descriptions || [])],
        points: serialized.points ? [...serialized.points] : undefined,
        elements: state.elements.map(snapshotSelectionState),
        group: serialized.group ? { ...serialized.group } : undefined,
        clientID: undefined,
        serverID: undefined,
        parentID: undefined,
        keyframes: undefined,
        lock: false,
        hidden: false,
        pinned: undefined,
        color: undefined,
    };
}

export function copySelection(objectStates: ObjectState[]): AnyAction {
    const job = getStore().getState().annotation.job.instance;
    job?.logger.log(EventScope.copyObject, { count: objectStates.length });

    return {
        type: AnnotationActionTypes.COPY_SELECTION,
        payload: {
            copiedStates: objectStates.map(snapshotSelectionState),
        },
    };
}

// removes the whole multi-selection as a single undoable change
export function removeSelectionAsync(force: boolean): ThunkAction {
    return async (dispatch, getState): Promise<void> => {
        const { annotation } = getState();
        if (!canRemoveAnnotations(annotation)) return;

        const {
            job: { instance: jobInstance },
            annotations: { states, selectedStatesID },
        } = annotation;

        const selectedStates = states
            .filter((state: any) => selectedStatesID.includes(state.clientID));
        if (!jobInstance || !selectedStates.length) {
            return;
        }

        try {
            const removedIDs: number[] = await jobInstance.annotations.removeBatch(selectedStates, force);
            if (removedIDs.length) {
                await jobInstance.logger.log(EventScope.deleteObject, { count: removedIDs.length });
                const removedIDSet = new Set(removedIDs);
                dispatch(selectObjects(selectedStatesID.filter((clientID: number): boolean => (
                    !removedIDSet.has(clientID)
                ))));
                await dispatch(fetchAnnotationsAsync());
            }
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.REMOVE_OBJECT_FAILED,
                payload: { error },
            });
        }
    };
}

function translateSelectionState(
    state: SerializedData,
    frame: number,
    dx: number,
    dy: number,
    zOrder: number,
    geometry?: Canvas['geometry'],
): SerializedData | null {
    const offsetPoints = (points: number[] | undefined, shapeType?: ShapeType): number[] | undefined => {
        if (!points) {
            return points;
        }
        if (shapeType === ShapeType.MASK) {
            // [...rle, left, top, right, bottom]
            const shifted = [...points];
            const n = shifted.length;
            shifted[n - 4] += dx;
            shifted[n - 3] += dy;
            shifted[n - 2] += dx;
            shifted[n - 1] += dy;
            return shifted;
        }
        return points.map((value, index) => value + (index % 2 === 0 ? dx : dy));
    };

    const finalizePoints = (points: number[] | undefined): number[] | undefined | null => {
        if (!points || !geometry || state.shapeType === ShapeType.SKELETON) {
            return points;
        }

        if (state.shapeType === ShapeType.MASK) {
            const croppedPoints = cvat.utils.cropMask(points, geometry.image.width, geometry.image.height);
            return croppedPoints.length >= 6 ? croppedPoints : null;
        }

        const canvasPoints = points.map((coordinate: number): number => coordinate + geometry.offset);
        return finalizePastedShapePoints(
            state.shapeType as ShapeType,
            canvasPoints,
            state.rotation || 0,
            geometry,
        );
    };

    const points = finalizePoints(offsetPoints(state.points, state.shapeType));
    if (points === null) {
        return null;
    }

    return {
        ...state,
        attributes: { ...state.attributes },
        descriptions: [...(state.descriptions || [])],
        points: state.shapeType === ShapeType.SKELETON ? undefined : points,
        zOrder,
        frame,
        elements: state.elements?.map((element) => translateSelectionState(element, frame, dx, dy, zOrder)) || [],
    };
}

function placeCopiedStatesAsync(
    copiedStates: SerializedData[],
    dx: number,
    dy: number,
    selectCreated: boolean,
    geometry?: Canvas['geometry'],
): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const {
            job: { instance: jobInstance },
            player: { frame: { number: frameNumber } },
            annotations: { zLayer: { cur: currentZOrder } },
        } = getStore().getState().annotation;
        if (!jobInstance || !copiedStates.length) {
            return;
        }

        const translatedStates = copiedStates.map((state): SerializedData | null => translateSelectionState(
            state,
            frameNumber,
            state.objectType === ObjectType.TAG ? 0 : dx,
            state.objectType === ObjectType.TAG ? 0 : dy,
            currentZOrder,
            state.objectType === ObjectType.TAG ? undefined : geometry,
        )).filter((state): state is SerializedData => state !== null);
        const statesToCreate = translatedStates.map((state): ObjectState => new cvat.classes.ObjectState(state));
        if (!statesToCreate.length) {
            return;
        }

        try {
            const clientIDs: number[] = await jobInstance.annotations.put(statesToCreate);
            await jobInstance.logger.log(EventScope.pasteObject, { count: clientIDs.length });
            await dispatch(fetchAnnotationsAsync());
            if (selectCreated) {
                dispatch(selectObjects(clientIDs));
            }
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.CREATE_ANNOTATIONS_FAILED,
                payload: { error },
            });
        }
    };
}

export const ShapeTypeToControl: Record<ShapeType, ActiveControl> = {
    [ShapeType.RECTANGLE]: ActiveControl.DRAW_RECTANGLE,
    [ShapeType.POLYLINE]: ActiveControl.DRAW_POLYLINE,
    [ShapeType.POLYGON]: ActiveControl.DRAW_POLYGON,
    [ShapeType.POINTS]: ActiveControl.DRAW_POINTS,
    [ShapeType.CUBOID]: ActiveControl.DRAW_CUBOID,
    [ShapeType.ELLIPSE]: ActiveControl.DRAW_ELLIPSE,
    [ShapeType.SKELETON]: ActiveControl.DRAW_SKELETON,
    [ShapeType.MASK]: ActiveControl.DRAW_MASK,
};

function startPastePlacementAsync(copiedStates: SerializedData[], selectCreated: boolean): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const {
            canvas: { instance: canvasInstance },
            player: { frame: { number: frameNumber } },
            annotations: { zLayer: { cur: currentZOrder } },
        } = getStore().getState().annotation;

        if (!copiedStates.length || !(canvasInstance instanceof Canvas)) {
            return;
        }

        const shapes = copiedStates.filter((state): boolean => state.objectType !== ObjectType.TAG);
        if (!shapes.length) {
            dispatch(placeCopiedStatesAsync(copiedStates, 0, 0, selectCreated));
            return;
        }

        let previewClientID = -1;
        const withPreviewIDs = (state: SerializedData, parentID: number | null = null): SerializedData => {
            const clientID = previewClientID--;
            return {
                ...state,
                clientID,
                parentID,
                group: state.group || { id: 0, color: '#000000' },
                elements: state.elements?.map((element) => withPreviewIDs(element, clientID)) || [],
            };
        };
        const initialStates = shapes.map((state): ObjectState => new cvat.classes.ObjectState(withPreviewIDs(
            translateSelectionState(state, frameNumber, 0, 0, currentZOrder) as SerializedData,
        )));

        canvasInstance.cancel();
        dispatch({
            type: AnnotationActionTypes.PASTE_SHAPE,
            payload: {
                activeControl: selectCreated ?
                    ActiveControl.PASTE_SELECTION :
                    ShapeTypeToControl[shapes[0].shapeType as ShapeType] || ActiveControl.CURSOR,
            },
        });
        canvasInstance.draw({
            enabled: true,
            initialStates,
            onDrawDone: (
                { offset }: { offset: { x: number; y: number } },
                _duration?: number,
                continueDraw?: boolean,
            ): void => {
                dispatch(placeCopiedStatesAsync(
                    copiedStates,
                    offset.x,
                    offset.y,
                    selectCreated && !continueDraw,
                    canvasInstance.geometry,
                ));
                if (!continueDraw) {
                    dispatch({
                        type: AnnotationActionTypes.UPDATE_ACTIVE_CONTROL,
                        payload: { activeControl: ActiveControl.CURSOR },
                    });
                }
            },
        });
    };
}

export function pasteSelectionAsync(): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const { copiedStates } = getStore().getState().annotation.drawing;
        if (copiedStates?.length) {
            dispatch(startPastePlacementAsync(copiedStates, true));
        }
    };
}

export function activateObject(
    activatedStateID: number | null,
    activatedElementID: number | null,
    activatedAttributeID: number | null,
): ThunkAction<void> {
    return (dispatch: ThunkDispatch, getState: () => CombinedState): void => {
        const state = getState();
        const lockedClientID = state.annotation.simplify.objectState?.clientID ?? null;

        if (lockedClientID !== null && activatedStateID !== lockedClientID) {
            return;
        }

        dispatch({
            type: AnnotationActionTypes.ACTIVATE_OBJECT,
            payload: {
                activatedStateID,
                activatedElementID,
                activatedAttributeID,
            },
        });
    };
}

export function collapseSidebar(): AnyAction {
    return {
        type: AnnotationActionTypes.COLLAPSE_SIDEBAR,
        payload: {},
    };
}

export function collapseAppearance(): AnyAction {
    return {
        type: AnnotationActionTypes.COLLAPSE_APPEARANCE,
        payload: {},
    };
}

export function collapseObjectItems(states: any[], collapsed: boolean): AnyAction {
    return {
        type: AnnotationActionTypes.COLLAPSE_OBJECT_ITEMS,
        payload: {
            states,
            collapsed,
        },
    };
}

export function switchPlay(playing: boolean): AnyAction {
    return {
        type: AnnotationActionTypes.SWITCH_PLAY,
        payload: {
            playing,
        },
    };
}

export function switchNavigationBlocked(navigationBlocked: boolean): AnyAction {
    return {
        type: AnnotationActionTypes.SWITCH_NAVIGATION_BLOCKED,
        payload: {
            navigationBlocked,
        },
    };
}

export function switchShowSearchFramesModal(visible: boolean): AnyAction {
    return {
        type: AnnotationActionTypes.CHANGE_SHOW_SEARCH_FRAMES_MODAL,
        payload: {
            visible,
        },
    };
}

function updateCachedChunks(ranges: string): AnyAction {
    return {
        type: AnnotationActionTypes.UPDATE_CACHED_CHUNKS,
        payload: { ranges },
    };
}

export function updateCachedChunksAsync(): ThunkAction {
    return async (dispatch: ThunkDispatch, getState: () => CombinedState): Promise<void> => {
        try {
            const state: CombinedState = getState();
            const job = state.annotation.job.instance as Job;
            if (!job) {
                return;
            }

            const includedFrames = state.annotation.job.frameNumbers;
            const chunks = await job.frames.cachedChunks() as number[];
            const { frameCount, dataChunkSize } = job;

            const ranges = chunks.map((chunk) => (
                [
                    includedFrames[chunk * dataChunkSize],
                    includedFrames[Math.min(frameCount - 1, (chunk + 1) * dataChunkSize - 1)],
                ]
            )).reduce<Array<[number, number]>>((acc, val) => {
                if (acc.length && acc[acc.length - 1][1] + 1 === val[0]) {
                    const newMax = val[1];
                    acc[acc.length - 1][1] = newMax;
                } else {
                    acc.push(val as [number, number]);
                }
                return acc;
            }, []).map(([start, end]) => `${start}:${end}`).join(';');

            dispatch(updateCachedChunks(ranges));
        } catch (_error) {
            // even if error happens here, do not need to notify the users
        }
    };
}

function confirmCanvasReady(): AnyAction {
    return {
        type: AnnotationActionTypes.CONFIRM_CANVAS_READY,
        payload: {},
    };
}

export function confirmCanvasReadyAsync(): ThunkAction {
    return async (dispatch: ThunkDispatch, getState: () => CombinedState): Promise<void> => {
        const state: CombinedState = getState();
        const { changeFrameEvent } = state.annotation.player.frame;
        await dispatch(updateCachedChunksAsync());
        dispatch(confirmCanvasReady());
        await changeFrameEvent?.close();
    };
}

export function changeFrameAsync(
    toFrame: number,
    fillBuffer?: boolean,
    frameStep?: number,
    forceUpdate?: boolean,
    skipSelectionHistory?: boolean,
): ThunkAction {
    return async (dispatch: ThunkDispatch, getState: () => CombinedState): Promise<void> => {
        const { jobInstance: job, frame } = receiveAnnotationsParameters();
        const state: CombinedState = getState();
        const isCurrentJob = (): boolean => getState().annotation.job.loadRequest === state.annotation.job.loadRequest;
        const {
            propagate: {
                visible: propagateVisible,
            },
            statistics: {
                visible: statisticsVisible,
            },
        } = state.annotation;

        try {
            if (toFrame < job.startFrame || toFrame > job.stopFrame) {
                throw Error(`Required frame ${toFrame} is out of the current job`);
            }

            if (toFrame === frame && !forceUpdate) {
                return;
            }

            if (!isAbleToChangeFrame(toFrame) || statisticsVisible || propagateVisible) {
                return;
            }

            const data = await job.frames.get(toFrame, fillBuffer, frameStep);
            if (!isCurrentJob()) return;

            dispatch({
                type: AnnotationActionTypes.CHANGE_FRAME,
                payload: {},
            });

            const changeFrameEvent = await job.logger.log(EventScope.changeFrame, {
                from: frame,
                to: toFrame,
                step: toFrame - frame,
                count: 1,
            }, true);

            const currentTime = new Date().getTime();
            let frameSpeed;
            switch (state.settings.player.frameSpeed) {
                case FrameSpeed.Fast: {
                    frameSpeed = (FrameSpeed.Fast as number) / 2;
                    break;
                }
                case FrameSpeed.Fastest: {
                    frameSpeed = (FrameSpeed.Fastest as number) / 3;
                    break;
                }
                default: {
                    frameSpeed = state.settings.player.frameSpeed as number;
                }
            }
            const delay = Math.max(
                0,
                Math.round(1000 / frameSpeed) - currentTime + (state.annotation.player.frame.changeTime as number),
            );

            if (!isCurrentJob()) return;

            const { selectedStatesID } = state.annotation.annotations;
            const { states, history: fetchedHistory } = await fetchAnnotations(toFrame);
            if (!isCurrentJob()) return;

            const selectedTrackIDs = new Set(state.annotation.annotations.states
                .filter((objectState: ObjectState): boolean => (
                    objectState.objectType === ObjectType.TRACK &&
                    selectedStatesID.includes(objectState.clientID as number)
                ))
                .map((objectState: ObjectState): number => objectState.clientID as number));
            const hiddenZLayers = state.annotation.annotations.zLayer.hiddenByFrame.get(toFrame) || new Set<number>();
            const availableTrackIDs = new Set(states
                .filter((objectState: ObjectState): boolean => (
                    objectState.objectType === ObjectType.TRACK && !objectState.outside && !objectState.hidden &&
                    !hiddenZLayers.has(objectState.zOrder)
                ))
                .map((objectState: ObjectState): number => objectState.clientID as number));
            const nextSelectedStatesID = selectedStatesID.filter((clientID: number): boolean => (
                selectedTrackIDs.has(clientID) && availableTrackIDs.has(clientID)
            ));
            let history = fetchedHistory;
            const selectionChanged = selectedStatesID.length !== nextSelectedStatesID.length ||
                selectedStatesID.some((clientID: number): boolean => !nextSelectedStatesID.includes(clientID));
            // Frame navigation can remove frame-local objects from the visible selection.
            // Do not let that transient change discard an annotation action waiting in Redo.
            if (!skipSelectionHistory && selectionChanged && !fetchedHistory.redo.length) {
                await job.actions.recordSelection(selectedStatesID, nextSelectedStatesID, frame);
                history = await job.actions.get();
            }

            if (!isCurrentJob()) return;

            if (state.annotation.workspace === Workspace.REVIEW) {
                userUnlockedInReviewMode.clear();
            }

            dispatch({
                type: AnnotationActionTypes.CHANGE_FRAME_SUCCESS,
                payload: {
                    number: toFrame,
                    data,
                    filename: data.filename,
                    relatedFiles: data.relatedFiles,
                    states,
                    selectedStatesID: nextSelectedStatesID,
                    history,
                    changeTime: currentTime + delay,
                    delay,
                    changeFrameEvent,
                },
            });
        } catch (error) {
            if (isCurrentJob() && error !== 'not needed') {
                dispatch({
                    type: AnnotationActionTypes.CHANGE_FRAME_FAILED,
                    payload: {
                        number: toFrame,
                        error,
                    },
                });
            }
        }
    };
}

function replayHistoryAsync(direction: 'undo' | 'redo'): ThunkAction {
    return async (dispatch, getState): Promise<void> => {
        const { annotation, review } = getState();
        const [action] = annotation.annotations.history[direction].slice(-1);
        const { jobInstance, frame, workspace } = receiveAnnotationsParameters();
        if (!action || !jobInstance || !canReplayHistoryAction(action[0], workspace)) return;

        const [name, actionFrame] = action;
        const isIssueEdit = name === HistoryActions.MOVED_ISSUE || name === HistoryActions.EDITED_ISSUE_CUBOID;
        if (isIssueEdit && (annotation.player.navigationBlocked || review.fetching.issueId !== null)) return;

        try {
            let affectedIDs: number[];
            if (isIssueEdit) dispatch(switchNavigationBlocked(true));
            try {
                const actionLog = await jobInstance.logger.log(
                    direction === 'undo' ? EventScope.undoAction : EventScope.redoAction,
                    { name, frame: actionFrame, count: 1 },
                    true,
                );
                affectedIDs = await jobInstance.actions[direction]();
                if (isIssueEdit) {
                    const history = await jobInstance.actions.get();
                    if (getState().annotation.job.instance !== jobInstance) return;
                    dispatch(reviewActions.issueMoveReplayed(history));
                }
                await actionLog.close();
            } finally {
                if (isIssueEdit && getState().annotation.job.instance === jobInstance) {
                    dispatch(switchNavigationBlocked(false));
                }
            }

            if (actionFrame !== null && (frame !== actionFrame || ['Removed frame', 'Restored frame'].includes(name))) {
                await dispatch(changeFrameAsync(actionFrame, undefined, undefined, true, true));
            } else if (!isIssueEdit) {
                await dispatch(fetchAnnotationsAsync());
            }

            if ([HistoryActions.CHANGED_SELECTION, HistoryActions.CHANGED_HIDDEN_AND_SELECTION]
                .includes(name as HistoryActions)) {
                dispatch(selectObjects(affectedIDs));
            } else if (direction === 'undo' && name === HistoryActions.REMOVED_SELECTION) {
                const { selectedStatesID } = getState().annotation.annotations;
                dispatch(selectObjects([...new Set([...selectedStatesID, ...affectedIDs])]));
            }
        } catch (error) {
            dispatch({
                type: direction === 'undo' ? AnnotationActionTypes.UNDO_ACTION_FAILED : AnnotationActionTypes.REDO_ACTION_FAILED,
                payload: { error },
            });
        }
    };
}

export function undoActionAsync(): ThunkAction {
    return replayHistoryAsync('undo');
}

export function redoActionAsync(): ThunkAction {
    return replayHistoryAsync('redo');
}

export function rotateCurrentFrame(rotation: Rotation): AnyAction {
    const state: CombinedState = getStore().getState();
    const {
        annotation: {
            player: {
                frame: { number: frameNumber },
                frameAngles,
            },
            job: {
                instance: job,
                instance: { startFrame },
            },
        },
        settings: {
            player: { rotateAll },
        },
    } = state;

    const frameAngle = (frameAngles[frameNumber - startFrame] + (rotation === Rotation.CLOCKWISE90 ? 90 : 270)) % 360;

    job.logger.log(EventScope.rotateImage);

    return {
        type: AnnotationActionTypes.ROTATE_FRAME,
        payload: {
            offset: frameNumber - state.annotation.job.instance.startFrame,
            angle: frameAngle,
            rotateAll,
        },
    };
}

export function resetCanvas(): AnyAction {
    return {
        type: AnnotationActionTypes.RESET_CANVAS,
        payload: {},
    };
}

export function closeJob(): ThunkAction {
    return async (dispatch: ThunkDispatch, getState): Promise<void> => {
        const { canvas, job } = getState().annotation;
        const { groundTruthInstance } = job.groundTruthInfo;

        // Invalidate the current load before asynchronous resource cleanup.
        dispatch({ type: AnnotationActionTypes.CLOSE_JOB });
        await groundTruthInstance?.close();
        await job.instance?.close();
        canvas.instance?.destroy();
    };
}

export function getJobAsync({
    taskID, jobID, initialFrame, initialFilters, queryParameters,
}: {
    taskID: number;
    jobID: number;
    initialFrame: number | null;
    initialFilters: object[];
    queryParameters: {
        initialOpenGuide: boolean;
        initialWorkspace: Workspace | null;
        defaultLabel: string | null;
        defaultPointsCount: number | null;
        defaultRotated: boolean;
    }
}): ThunkAction {
    return async (dispatch: ThunkDispatch, getState): Promise<void> => {
        const { annotation, settings: { player: { showDeletedFrames } } } = getState();
        const previousJob = annotation.job.instance;
        const switchingJob = previousJob != null && previousJob.id !== jobID;
        if (switchingJob) {
            dispatch(saveLogsAsync());
        }
        const closingJob = switchingJob ? dispatch(closeJob()) : null;

        const request = {};
        const isCurrentLoad = (): boolean => getState().annotation.job.loadRequest === request;
        dispatch({
            type: AnnotationActionTypes.GET_JOB,
            payload: { requestedId: jobID, request },
        });

        try {
            if (closingJob) await closingJob;
            if (!isCurrentLoad()) return;

            if (!Number.isInteger(taskID) || !Number.isInteger(jobID)) {
                throw new Error('Requested resource id is not valid');
            }

            const start = Date.now();

            getCore().config.globalObjectsCounter = 0;
            const [job] = await cvat.jobs.get({ jobID });
            if (!isCurrentLoad()) return;

            let gtJob: Job | null = null;
            if (job.type === JobType.ANNOTATION || job.type === JobType.REPLICA) {
                try {
                    [gtJob] = await cvat.jobs.get({ taskID, type: JobType.GROUND_TRUTH });
                } catch (_e) {
                    // gtJob is not available for workers
                    // do nothing
                }
            }

            // frame query parameter does not work for GT job
            const frameNumber = Number.isInteger(initialFrame) && gtJob?.id !== job.id ?
                initialFrame as number :
                (await job.frames.search(
                    { notDeleted: !showDeletedFrames }, job.startFrame, job.stopFrame,
                )) || job.startFrame;

            const isAudio = job.dimension === DimensionType.DIMENSION_1D;
            const frameData = isAudio ? null : await job.frames.get(frameNumber);
            const jobMeta = await cvat.frames.getMeta('job', job.id);
            const frameNumbers = await job.frames.frameNumbers();
            if (frameData) {
                try {
                    await frameData.data();
                } catch (_error) {
                    // do nothing, user will be notified when data request is done
                }
            }

            await job.annotations.clear({ reload: true });

            const issues = await job.issues();
            const colors = [...cvat.enums.colors];

            let groundTruthJobFramesMeta = null;
            let validationLayout = null;
            if (gtJob) {
                await gtJob.annotations.clear({ reload: true }); // fetch gt annotations from the server
                groundTruthJobFramesMeta = await cvat.frames.getMeta('job', gtJob.id);
                validationLayout = await job.validationLayout();
            }

            let conflicts: QualityConflict[] = [];
            if (gtJob) {
                try {
                    const [report] = await cvat.analytics.quality.reports({ jobID: job.id, target: 'job' });
                    if (report) {
                        conflicts = await cvat.analytics.quality.conflicts({ reportID: report.id });
                    }
                } catch (error) {
                    dispatch({
                        type: AnnotationActionTypes.GET_QUALITY_CONFLICTS_FAILED,
                        payload: { error },
                    });
                }
            }

            await job.logger.log(EventScope.loadJob, { duration: Date.now() - start });

            if (!isCurrentLoad()) return;

            const openTime = Date.now();
            dispatch({
                type: AnnotationActionTypes.GET_JOB_SUCCESS,
                payload: {
                    openTime,
                    job,
                    frameNumbers,
                    jobMeta,
                    queryParameters,
                    groundTruthInstance: gtJob || null,
                    groundTruthJobFramesMeta,
                    validationLayout,
                    issues,
                    conflicts,
                    frameNumber,
                    frameFilename: frameData?.filename,
                    relatedFiles: frameData?.relatedFiles ?? 0,
                    frameData,
                    colors,
                    filters: initialFilters,
                },
            });

            if (job.dimension === DimensionType.DIMENSION_1D) {
                dispatch(loadAudioDataAsync(job, jobMeta));
                dispatch(fetchAnnotationsAsync());
            } else {
                dispatch(fetchAnnotationsAsync());
                dispatch(changeFrameAsync(frameNumber, false));
            }
        } catch (error) {
            if (!isCurrentLoad()) return;

            dispatch({
                type: AnnotationActionTypes.GET_JOB_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function saveAnnotationsAsync(): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const { jobInstance } = receiveAnnotationsParameters();

        dispatch({
            type: AnnotationActionTypes.SAVE_ANNOTATIONS,
            payload: {},
        });

        try {
            const saveJobEvent = await jobInstance.logger.log(EventScope.saveJob, {}, true);

            await jobInstance.frames.save();
            await jobInstance.annotations.save();
            await saveJobEvent.close();
            dispatch(saveLogsAsync());

            if (jobInstance instanceof cvat.classes.Job && jobInstance.state === cvat.enums.JobState.NEW) {
                await dispatch(updateJobAsync(jobInstance, { state: JobState.IN_PROGRESS }));
            }

            dispatch({
                type: AnnotationActionTypes.SAVE_ANNOTATIONS_SUCCESS,
                payload: {},
            });

            dispatch(fetchAnnotationsAsync());
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.SAVE_ANNOTATIONS_FAILED,
                payload: {
                    error,
                },
            });

            throw error;
        }
    };
}

export function finishCurrentJobAsync(onSuccess: () => void): ThunkAction {
    return async (dispatch: ThunkDispatch, getState) => {
        const state = getState();
        const beforeCallbacks = state.plugins.callbacks.annotationPage.header.menu.beforeJobFinish;
        const { jobInstance } = receiveAnnotationsParameters();

        await dispatch(saveAnnotationsAsync());

        for await (const callback of beforeCallbacks) {
            const result = await callback();
            if (result?.preventJobStatusChange) {
                return;
            }
        }

        if (jobInstance.state !== JobState.COMPLETED) {
            await dispatch(updateJobAsync(jobInstance, { state: JobState.COMPLETED }));
        }

        onSuccess();
    };
}

// used to reproduce the latest drawing (in case of tags just creating) by using N
export function rememberObject(createParams: {
    activeObjectType?: ObjectType;
    activeLabelID?: number;
    activeShapeType?: ShapeType | null;
    activeNumOfPoints?: number;
    activeRectDrawingMethod?: RectDrawingMethod;
    activeCuboidDrawingMethod?: CuboidDrawingMethod;
    activeSimplifyPoly?: boolean;
}, updateCurrentControl = true): AnyAction {
    return {
        type: AnnotationActionTypes.REMEMBER_OBJECT,
        payload: { ...createParams, updateCurrentControl },
    };
}

export function updateActiveControl(activeControl: ActiveControl, preserveSelection = false): ActionWithPayload<
    AnnotationActionTypes.UPDATE_ACTIVE_CONTROL, { activeControl: ActiveControl; preserveSelection: boolean }
> {
    return createAction(AnnotationActionTypes.UPDATE_ACTIVE_CONTROL, { activeControl, preserveSelection });
}

export function addCameraRayFromContextImagePoint(
    relatedImageName: string,
    pixel: [number, number],
): ThunkAction<boolean> {
    return (dispatch: ThunkDispatch, getState: () => CombinedState): boolean => {
        const state = getState();
        const { number: frame, data: frameData } = state.annotation.player.frame;
        const cameraRays = state.annotation.canvas.cameraRays[frame] || [];

        const calibratedRelatedImagesMetadata = frameData?.calibratedRelatedImagesMetadata;
        if (!calibratedRelatedImagesMetadata || !calibratedRelatedImagesMetadata.length) {
            return false;
        }

        const meta = getRelatedImageMetadata(
            calibratedRelatedImagesMetadata,
            relatedImageName,
        );
        if (!meta) {
            return false;
        }

        const cameraRay = cameraRayFromImagePoint(meta, pixel);
        if (!cameraRay) {
            return false;
        }

        const relatedImageIndex = calibratedRelatedImagesMetadata.indexOf(meta);
        const color = cvat.enums.colors[relatedImageIndex % cvat.enums.colors.length];
        dispatch({
            type: AnnotationActionTypes.UPDATE_CAMERA_RAYS,
            payload: {
                frame,
                cameraRays: [...cameraRays, {
                    id: `camera-ray:${nextCameraRayID++}`,
                    color,
                    relatedImageName,
                    pixel,
                }],
            },
        });

        return true;
    };
}

export function removeCameraRay(id: string): AnyAction {
    return {
        type: AnnotationActionTypes.REMOVE_CAMERA_RAY,
        payload: {
            id,
        },
    };
}

export function clearContextImageCameraRays(relatedImageName: string): AnyAction {
    return {
        type: AnnotationActionTypes.CLEAR_CONTEXT_IMAGE_CAMERA_RAYS,
        payload: {
            relatedImageName,
        },
    };
}

export function clearCurrentFrameCameraRays(): AnyAction {
    return {
        type: AnnotationActionTypes.CLEAR_CURRENT_FRAME_CAMERA_RAYS,
    };
}

function dispatchAnnotationsUpdate(
    dispatch: ThunkDispatch,
    states: CombinedState['annotation']['annotations']['states'],
    history: CombinedState['annotation']['annotations']['history'],
): void {
    dispatch({
        type: AnnotationActionTypes.UPDATE_ANNOTATIONS_SUCCESS,
        payload: {
            states,
            history,
        },
    });
}

async function updateObjectsLayers(
    dispatch: ThunkDispatch,
    update: (jobInstance: Job) => Promise<ObjectState[]>,
): Promise<void> {
    const { jobInstance, workspace } = receiveAnnotationsParameters();
    try {
        let updatedStates = await update(jobInstance);
        if (!updatedStates.length) {
            return;
        }

        if (workspace === Workspace.REVIEW) {
            updatedStates = lockStatesForReviewWorkspace(updatedStates);
        }

        dispatch(activateObject(null, null, null));
        dispatchAnnotationsUpdate(dispatch, updatedStates, await jobInstance.actions.get());
    } catch (error) {
        dispatch({
            type: AnnotationActionTypes.UPDATE_ANNOTATIONS_FAILED,
            payload: { error },
        });
        dispatch(fetchAnnotationsAsync());
    }
}

function updateAnnotationStatesAsync(
    statesToUpdate: ObjectState[],
    saveBatch?: (job: Job, states: ObjectState[]) => Promise<void>,
): ThunkAction {
    return async (dispatch: ThunkDispatch, getState): Promise<void> => {
        const { jobInstance, workspace } = receiveAnnotationsParameters();
        try {
            if (statesToUpdate.some((state): boolean => state.updateFlags.zOrder)) {
                // deactivate object to visualize changes immediately (UX)
                dispatch(activateObject(null, null, null));
            }

            const statesToSave = statesToUpdate.filter((objectState) => !objectState.isGroundTruth);
            if (!statesToSave.length) {
                return;
            }

            if (saveBatch) {
                await saveBatch(jobInstance, statesToSave);
                dispatch(fetchAnnotationsAsync());
                return;
            }

            const promises = statesToSave.map((objectState) => objectState.save());
            let states = await Promise.all(promises);

            if (workspace === Workspace.REVIEW) {
                states = lockStatesForReviewWorkspace(states);
            }

            const needToUpdateAll = states
                .some((state) => state.shapeType === ShapeType.MASK || state.parentID !== null);
            if (needToUpdateAll) {
                dispatch(fetchAnnotationsAsync());
                return;
            }

            const history = await jobInstance.actions.get();
            const currentState = getState();
            if (currentState.annotation.job.instance !== jobInstance) return;
            if (states.some((objectState) => objectState.frame !== currentState.annotation.player.frame.number)) {
                // A background update (such as simplification cleanup) must not replace another frame's track state.
                await dispatch(fetchAnnotationsAsync());
                return;
            }
            dispatchAnnotationsUpdate(dispatch, states, history);
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.UPDATE_ANNOTATIONS_FAILED,
                payload: { error },
            });
            dispatch(fetchAnnotationsAsync());
        }
    };
}

export function updateAnnotationsAsync(statesToUpdate: ObjectState[], batch = false): ThunkAction {
    return updateAnnotationStatesAsync(
        statesToUpdate,
        batch ? (job, states) => job.annotations.saveStates(states) : undefined,
    );
}

export function updateAnnotationsBatchAsync(statesToUpdate: ObjectState[]): ThunkAction {
    return updateAnnotationsAsync(statesToUpdate, true);
}

export function moveAnnotationsAsync(statesToMove: ObjectState[]): ThunkAction {
    return updateAnnotationStatesAsync(statesToMove, (job, states) => job.annotations.moveStates(states));
}

export function rotateActiveObjectOrFrame(rotation: Rotation): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const state: CombinedState = getStore().getState();
        const {
            annotation: {
                annotations: { activatedStateID, states },
            },
        } = state;

        const activatedState = states.find((objectState) => objectState.clientID === activatedStateID);
        const degrees = rotation === Rotation.CLOCKWISE90 ? 90 : -90;

        if (activatedState) {
            if (!activatedState.isGroundTruth && !activatedState.lock &&
                changeObjectOrientation(activatedState, degrees)) {
                dispatch(updateAnnotationsBatchAsync([activatedState]));
            }
            return;
        }

        dispatch(rotateCurrentFrame(rotation));
    };
}

export function updateLayerAsync(
    frame: number,
    placement: { exact: number } | { before: number } | { after: number },
    statesToMove: ObjectState[],
): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        await updateObjectsLayers(
            dispatch,
            (jobInstance) => jobInstance.annotations.updateLayer(frame, placement, statesToMove),
        );
    };
}

export function compactLayersAsync(frame: number): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        await updateObjectsLayers(
            dispatch,
            (jobInstance) => jobInstance.annotations.compactLayers(frame),
        );
    };
}

export function changeWorkspaceAsync(workspace: Workspace): ThunkAction {
    return async (dispatch: ThunkDispatch, getState): Promise<void> => {
        const state = getState();
        const { workspace: currentWorkspace } = state.annotation;

        if (currentWorkspace === Workspace.REVIEW && workspace !== Workspace.REVIEW) {
            userUnlockedInReviewMode.clear();
        }

        dispatch(changeWorkspace(workspace));

        // Re-fetch annotations to apply or remove the Proxy wrapper
        if (currentWorkspace === Workspace.REVIEW || workspace === Workspace.REVIEW) {
            dispatch(fetchAnnotationsAsync());
        }
    };
}

export function createAnnotationsAsync(
    statesToCreate: (ObjectState | AudioIntervalState)[],
    source: AnnotationSource = AnnotationSource.OTHER,
): ThunkAction<Promise<number[]>> {
    return async (dispatch: ThunkDispatch): Promise<number[]> => {
        try {
            const { jobInstance } = receiveAnnotationsParameters();
            const clientIds = await jobInstance.annotations.put(statesToCreate);
            // Reveal layers after creation so newly created objects are immediately visible.
            const createdZLayers = Array.from(new Set(statesToCreate.flatMap((state) => (
                'zOrder' in state && typeof state.zOrder === 'number' ? [state.zOrder] : []
            ))));
            dispatch(showZLayers(createdZLayers));
            await dispatch(fetchAnnotationsAsync());

            if (source === AnnotationSource.DRAW_SIMPLIFIED_POLY && statesToCreate.length === 1) {
                const [clientId] = clientIds;
                dispatch(switchSimplifyVisibility(clientId));
            }

            return clientIds;
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.CREATE_ANNOTATIONS_FAILED,
                payload: {
                    error,
                },
            });
            return [];
        }
    };
}

export function mergeAnnotationsAsync(statesToMerge: any[]): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        try {
            const { jobInstance } = receiveAnnotationsParameters();
            await jobInstance.annotations.merge(statesToMerge);
            dispatch(fetchAnnotationsAsync());
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.MERGE_ANNOTATIONS_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function resetAnnotationsGroup(): AnyAction {
    return {
        type: AnnotationActionTypes.RESET_ANNOTATIONS_GROUP,
        payload: {},
    };
}

export function groupAnnotationsAsync(statesToGroup: any[], resetOverride?: boolean): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        try {
            const { jobInstance } = receiveAnnotationsParameters();
            const reset = typeof resetOverride === 'boolean' ?
                resetOverride : getStore().getState().annotation.annotations.resetGroupFlag;

            // The action below set resetFlag to false
            dispatch({
                type: AnnotationActionTypes.GROUP_ANNOTATIONS,
                payload: {},
            });

            await jobInstance.annotations.group(statesToGroup, reset);
            dispatch(fetchAnnotationsAsync());
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.GROUP_ANNOTATIONS_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function groupSelectedAnnotationsAsync(reset = false): ThunkAction {
    return async (dispatch: ThunkDispatch, getState): Promise<void> => {
        const { states, selectedStatesID } = getState().annotation.annotations;
        const selectedIDs = new Set(selectedStatesID);
        const selectedStates = states.filter((state: ObjectState): boolean => (
            selectedIDs.has(state.clientID as number)
        ));
        if (selectedStates.some((state: ObjectState): boolean => state.isGroundTruth) ||
            (reset && !selectedStates.some((state: ObjectState): boolean => !!state.group?.id)) ||
            (!reset && selectedStates.length < 2)) {
            return;
        }

        await dispatch(groupAnnotationsAsync(selectedStates, reset));
    };
}

export function joinAnnotationsAsync(
    statesToJoin: CombinedState['annotation']['annotations']['states'],
    points: number[][],
): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        try {
            const { jobInstance } = receiveAnnotationsParameters();

            await jobInstance.annotations.join(statesToJoin, points);
            dispatch(fetchAnnotationsAsync());
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.JOIN_ANNOTATIONS_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function sliceAnnotationsAsync(
    state: CombinedState['annotation']['annotations']['states'][0],
    results: number[][],
): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        try {
            const { jobInstance } = receiveAnnotationsParameters();
            await jobInstance.annotations.slice(state, results);
            dispatch(fetchAnnotationsAsync());
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.SLICE_ANNOTATIONS_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function splitAnnotationsAsync(state: CombinedState['annotation']['annotations']['states'][0]): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const { jobInstance, frame } = receiveAnnotationsParameters();
        try {
            await jobInstance.annotations.split(state, frame);
            dispatch(fetchAnnotationsAsync());
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.SPLIT_ANNOTATIONS_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function changeGroupColorAsync(group: number, color: string): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const state: CombinedState = getStore().getState();
        const groupStates = state.annotation.annotations.states.filter(
            (_state: any): boolean => _state.group.id === group,
        );

        for (const objectState of groupStates) {
            objectState.group.color = color;
        }

        dispatch(updateAnnotationsAsync(groupStates));
    };
}

export function searchAnnotationsAsync(
    sessionInstance: NonNullable<CombinedState['annotation']['job']['instance']>,
    frameFrom: number,
    frameTo: number,
    generalFilters?: {
        isEmptyFrame: boolean;
    },
): ThunkAction {
    return async (dispatch: ThunkDispatch, getState): Promise<void> => {
        try {
            const {
                settings: {
                    player: { showDeletedFrames },
                },
                annotation: {
                    annotations: { filters },
                },
            } = getState();

            const frame = await sessionInstance.annotations
                .search(
                    frameFrom,
                    frameTo,
                    {
                        allowDeletedFrames: showDeletedFrames,
                        ...(
                            generalFilters ? { generalFilters } : { annotationsFilters: filters }
                        ),
                    },
                );
            if (frame !== null) {
                dispatch(changeFrameAsync(frame));
            }
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.SEARCH_ANNOTATIONS_FAILED,
                payload: {
                    error,
                },
            });
        }
    };
}

export function searchChaptersAsync(
    sessionInstance: NonNullable<CombinedState['annotation']['job']['instance']>,
    frameFrom: number,
    frameTo: number,
) {
    return async (dispatch: ThunkDispatch, getState: () => CombinedState): Promise<void> => {
        try {
            const {
                settings: {
                    player: { showDeletedFrames },
                },
            } = getState();

            const frame = await sessionInstance.frames
                .search(
                    {
                        notDeleted: showDeletedFrames,
                        chapterMark: true,
                    },
                    frameFrom,
                    frameTo,
                );
            if (frame !== null) {
                dispatch(changeFrameAsync(frame));
            }
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.SEARCH_CHAPTERS_FAILED,
                payload: { error },
            });
        }
    };
}

export function pasteShapeAsync(): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const {
            canvas: { instance: canvasInstance },
            player: {
                frame: { number: frameNumber },
            },
            drawing: { activeInitialState: initialState },
        } = getStore().getState().annotation;

        if (initialState && canvasInstance) {
            const activeControl = ShapeTypeToControl[initialState.shapeType as ShapeType] || ActiveControl.CURSOR;

            canvasInstance.cancel();
            dispatch({
                type: AnnotationActionTypes.PASTE_SHAPE,
                payload: {
                    activeControl,
                },
            });

            if (initialState.objectType === ObjectType.TAG) {
                const objectState = new cvat.classes.ObjectState({
                    objectType: ObjectType.TAG,
                    label: initialState.label,
                    attributes: initialState.attributes,
                    frame: frameNumber,
                });
                dispatch(createAnnotationsAsync([objectState]));
            } else {
                canvasInstance.draw({
                    enabled: true,
                    initialState,
                    ...(initialState.shapeType === ShapeType.SKELETON ?
                        { skeletonSVG: initialState.label.structure.svg } : {}),
                });
            }
        }
    };
}

export function interactWithCanvas(
    activeInteractor: MLModel | OpenCVTool,
    activeLabelID: number,
    activeInteractorParameters: CombinedState['annotation']['drawing']['activeInteractorParameters'],
): AnyAction {
    return {
        type: AnnotationActionTypes.INTERACT_WITH_CANVAS,
        payload: {
            activeInteractor,
            activeLabelID,
            activeInteractorParameters,
        },
    };
}

export function repeatDrawShapeAsync(): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const {
            canvas: { instance: canvasInstance },
            annotations: { states },
            job: { labels },
            player: {
                frame: { number: frameNumber },
            },
            drawing: {
                activeInteractor,
                activeInteractorParameters,
                activeObjectType,
                activeLabelID,
                activeShapeType,
                activeNumOfPoints,
                activeRectDrawingMethod,
                activeCuboidDrawingMethod,
                activeSimplifyPoly,
            },
        } = getStore().getState().annotation;

        let activeControl = ActiveControl.CURSOR;
        if (activeInteractor && activeInteractorParameters && activeLabelID && canvasInstance instanceof Canvas) {
            canvasInstance.interact({ enabled: true, ...activeInteractorParameters });
            dispatch(interactWithCanvas(activeInteractor, activeLabelID, activeInteractorParameters));

            return;
        }

        if (activeObjectType !== ObjectType.TAG) {
            activeControl = ShapeTypeToControl[activeShapeType];
        }

        if (canvasInstance instanceof Canvas) {
            canvasInstance.cancel();
        }

        dispatch({
            type: AnnotationActionTypes.REPEAT_DRAW_SHAPE,
            payload: {
                activeControl,
            },
        });

        const [activeLabel] = labels.filter((label: any) => label.id === activeLabelID);
        if (!activeLabel) {
            throw new Error(`Label with ID ${activeLabelID}, was not found`);
        }

        if (activeObjectType === ObjectType.TAG) {
            const tags = states.filter((objectState: any): boolean => objectState.objectType === ObjectType.TAG);
            if (tags.every((objectState: any): boolean => objectState.label.id !== activeLabelID)) {
                const objectState = new cvat.classes.ObjectState({
                    objectType: ObjectType.TAG,
                    label: labels.filter((label: any) => label.id === activeLabelID)[0],
                    frame: frameNumber,
                });
                dispatch(createAnnotationsAsync([objectState]));
            }
        } else if (canvasInstance) {
            const effectiveSimplifyPoly = typeof activeNumOfPoints !== 'undefined' ? false : activeSimplifyPoly;
            canvasInstance.draw({
                enabled: true,
                rectDrawingMethod: activeRectDrawingMethod,
                cuboidDrawingMethod: activeCuboidDrawingMethod,
                numberOfPoints: activeNumOfPoints,
                shapeType: activeShapeType,
                crosshair: [ShapeType.RECTANGLE, ShapeType.CUBOID, ShapeType.ELLIPSE].includes(activeShapeType),
                skeletonSVG: activeShapeType === ShapeType.SKELETON ? activeLabel.structure!.svg : undefined,
                simplifyPoly: effectiveSimplifyPoly,
            });
        }
    };
}

export function redrawShapeAsync(): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const {
            annotations: { activatedStateID, states },
            canvas: { instance: canvasInstance },
            drawing: { activeRectDrawingMethod },
        } = getStore().getState().annotation;

        if (activatedStateID !== null) {
            const [state] = states.filter((_state: any): boolean => _state.clientID === activatedStateID);
            if (state && state.objectType !== ObjectType.TAG) {
                const activeControl = ShapeTypeToControl[state.shapeType as ShapeType] || ActiveControl.CURSOR;
                if (canvasInstance instanceof Canvas) {
                    canvasInstance.cancel();
                }

                dispatch({
                    type: AnnotationActionTypes.REPEAT_DRAW_SHAPE,
                    payload: {
                        activeControl,
                    },
                });

                canvasInstance.draw({
                    skeletonSVG: state.shapeType === ShapeType.SKELETON ? state.label.structure.svg : undefined,
                    enabled: true,
                    redraw: activatedStateID,
                    shapeType: state.shapeType,
                    rectDrawingMethod: activeRectDrawingMethod,
                    crosshair: [ShapeType.RECTANGLE, ShapeType.CUBOID, ShapeType.ELLIPSE].includes(state.shapeType),
                });
            }
        }
    };
}

export function setForceExitAnnotationFlag(forceExit: boolean): AnyAction {
    return {
        type: AnnotationActionTypes.SET_FORCE_EXIT_ANNOTATION_PAGE_FLAG,
        payload: {
            forceExit,
        },
    };
}

export function setNavigationType(navigationType: NavigationType): AnyAction {
    return {
        type: AnnotationActionTypes.SET_NAVIGATION_TYPE,
        payload: {
            navigationType,
        },
    };
}

export function deleteFrameAsync(frame: number): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const { jobInstance } = receiveAnnotationsParameters();
        const state: CombinedState = getStore().getState();
        const {
            annotation: {
                canvas: {
                    instance: canvasInstance,
                },
            },
            settings: {
                player: { showDeletedFrames },
            },
        } = state;

        try {
            dispatch({ type: AnnotationActionTypes.DELETE_FRAME });

            if (canvasInstance &&
                canvasInstance.mode() !== Canvas2DMode.IDLE &&
                canvasInstance.mode() !== Canvas3DMode.IDLE) {
                canvasInstance.cancel();
            }
            await jobInstance.frames.delete(frame);
            dispatch({
                type: AnnotationActionTypes.DELETE_FRAME_SUCCESS,
                payload: {
                    data: await jobInstance.frames.get(frame),
                },
            });
            dispatch(fetchAnnotationsAsync());
            let notDeletedFrame = await jobInstance.frames.search(
                { notDeleted: !showDeletedFrames }, frame, jobInstance.stopFrame,
            );
            if (notDeletedFrame === null && jobInstance.startFrame !== frame) {
                notDeletedFrame = await jobInstance.frames.search(
                    { notDeleted: !showDeletedFrames }, frame, jobInstance.startFrame,
                );
            }
            if (notDeletedFrame !== null) {
                dispatch(changeFrameAsync(notDeletedFrame));
            }
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.DELETE_FRAME_FAILED,
                payload: { error },
            });
        }
    };
}

export function restoreFrameAsync(frame: number): ThunkAction {
    return async (dispatch: ThunkDispatch): Promise<void> => {
        const { jobInstance } = receiveAnnotationsParameters();

        try {
            dispatch({ type: AnnotationActionTypes.RESTORE_FRAME });

            await jobInstance.frames.restore(frame);
            dispatch({
                type: AnnotationActionTypes.RESTORE_FRAME_SUCCESS,
                payload: {
                    data: await jobInstance.frames.get(frame),
                },
            });
            dispatch(fetchAnnotationsAsync());
        } catch (error) {
            dispatch({
                type: AnnotationActionTypes.RESTORE_FRAME_FAILED,
                payload: { error },
            });
        }
    };
}

export function changeHideActiveObjectAsync(hide: boolean, save = true): ThunkAction {
    return async (dispatch: ThunkDispatch, getState): Promise<void> => {
        const state = getState();
        const { instance: canvas } = state.annotation.canvas;
        if (canvas) {
            (canvas as Canvas).configure({
                hideEditedObject: hide,
            });

            const { objectState } = state.annotation.editing;
            if (objectState && save) {
                objectState.hidden = hide;
                await dispatch(updateAnnotationsAsync([objectState]));
            }

            dispatch({
                type: AnnotationActionTypes.HIDE_ACTIVE_OBJECT,
                payload: {
                    hide,
                },
            });
        }
    };
}

export function updateEditedStateAsync(objectState: ObjectState | null): ThunkAction {
    return async (dispatch: ThunkDispatch, getState): Promise<void> => {
        let newActiveObjectHidden = false;
        if (objectState) {
            newActiveObjectHidden = objectState.hidden;
        }

        dispatch({
            type: AnnotationActionTypes.UPDATE_EDITED_STATE,
            payload: {
                objectState,
            },
        });

        const state = getState();
        const { activeObjectHidden } = state.annotation.canvas;
        if (activeObjectHidden !== newActiveObjectHidden) {
            dispatch(changeHideActiveObjectAsync(newActiveObjectHidden));
        }
    };
}
