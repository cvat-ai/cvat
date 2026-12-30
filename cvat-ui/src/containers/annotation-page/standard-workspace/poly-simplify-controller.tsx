// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, {
    useCallback, useEffect, useRef, useState,
} from 'react';
import { connect } from 'react-redux';
import notification from 'antd/lib/notification';

import {
    activateObject as activateObjectAction,
    switchSimplifyVisibility as switchSimplifyVisibilityAction,
    updateAnnotationsAsync,
} from 'actions/annotation-actions';
import PolySimplifyControl from 'components/annotation-page/standard-workspace/controls-side-bar/poly-simplify-control';
import CVATMarkdown from 'components/common/cvat-markdown';
import { Canvas, CanvasMode } from 'cvat-canvas-wrapper';
import { Canvas3d } from 'cvat-canvas3d-wrapper';
import { Job, ObjectState, ShapeType } from 'cvat-core-wrapper';
import { CombinedState } from 'reducers';
import openCVWrapper from 'utils/opencv-wrapper/opencv-wrapper';
import { ThunkDispatch } from 'utils/redux';

interface StateToProps {
    objectState: ObjectState | null;
    originalPoints: number[] | null;
    jobInstance: Job | null;
    canvasInstance: Canvas | Canvas3d | null;
    frameNumber: number;
    defaultApproxPolyAccuracy: number;
    repeatDrawShapeShortcut: { sequences: string[] };
}

interface DispatchToProps {
    activateObject(clientID: number): void;
    updateState(objectState: ObjectState): Promise<void>;
    close(clientID: number): void;
}

type Props = StateToProps & DispatchToProps;

interface SessionProps extends Omit<Props, 'objectState' | 'jobInstance'> {
    objectState: ObjectState;
    jobInstance: Job;
}

interface SessionControls {
    visible: boolean;
    approxPolyAccuracy: number;
    onChangeAccuracy(value: number): void;
    apply(points: number[]): Promise<void>;
    cancel(): Promise<void>;
    updatePreview(points: number[]): Promise<void>;
}

enum SimplifyState {
    INITIALIZING = 'initializing',
    ACTIVE = 'active',
    FINISHING = 'finishing',
    FINISHED = 'finished',
}

interface SimplifySession extends Pick<SessionProps, 'objectState' | 'jobInstance' | 'updateState' | 'close'> {
    mounted: boolean;
    phase: SimplifyState;
    frozen: boolean;
    needsRestore: boolean;
    pending: Promise<void>;
    frameNumber: number;
    originalPoints: number[];
}

// History belongs to the job, so a new session must wait for its predecessor's full cleanup.
const sessionCompletionByJob = new WeakMap<Job, Promise<void>>();

function usePolySimplifySession(props: SessionProps): SessionControls {
    const [controlsVisible, setControlsVisible] = useState(false);
    const [approxPolyAccuracy, setApproxPolyAccuracy] = useState(props.defaultApproxPolyAccuracy);
    const propsRef = useRef(props);
    propsRef.current = props;
    const sessionRef = useRef<SimplifySession | null>(null);
    const isCurrentFrame = useCallback((session: SimplifySession): boolean => (
        session.frameNumber === propsRef.current.frameNumber && session.jobInstance === propsRef.current.jobInstance
    ), []);

    const enqueue = useCallback((currentSession: SimplifySession, operation: () => Promise<void>): Promise<void> => {
        const session = currentSession;
        const pending = session.pending.then(operation);
        // Keep cleanup runnable even if an earlier operation fails.
        session.pending = pending.catch(() => {});
        return pending;
    }, []);

    const unfreeze = useCallback(async (currentSession: SimplifySession): Promise<void> => {
        const session = currentSession;
        if (session.frozen) {
            session.frozen = false;
            await session.jobInstance.actions.freeze(false);
        }
    }, []);

    const restore = useCallback(async (currentSession: SimplifySession): Promise<void> => {
        const session = currentSession;
        const { objectState, updateState } = session;
        try {
            if (session.phase !== SimplifyState.FINISHED && session.needsRestore) {
                objectState.points = [...session.originalPoints];
                await updateState(objectState);
                session.needsRestore = false;
            }
        } finally {
            await unfreeze(session);
            session.phase = SimplifyState.FINISHED;
        }
    }, [unfreeze]);

    const cancel = useCallback(async (): Promise<void> => {
        const session = sessionRef.current;
        if (!session || session.phase === SimplifyState.FINISHING || session.phase === SimplifyState.FINISHED) return;
        session.phase = SimplifyState.FINISHING;
        await enqueue(session, async (): Promise<void> => {
            try {
                await restore(session);
            } finally {
                if (session.mounted) session.close(session.objectState.clientID as number);
            }
        });
    }, [enqueue, restore]);

    const apply = useCallback(async (simplifiedPoints: number[]): Promise<void> => {
        const session = sessionRef.current;
        if (!session || !session.mounted || session.phase !== SimplifyState.ACTIVE || !isCurrentFrame(session)) return;
        session.phase = SimplifyState.FINISHING;
        const { objectState, updateState, close } = session;
        await enqueue(session, async (): Promise<void> => {
            try {
                if (!openCVWrapper.isInitialized) {
                    await openCVWrapper.initialize(() => {});
                }
                if (!session.mounted || !isCurrentFrame(session)) return;

                // Restore while history is frozen, then record only the final simplification.
                objectState.points = [...session.originalPoints];
                await updateState(objectState);
                session.needsRestore = false;
                if (!session.mounted || !isCurrentFrame(session)) return;

                await unfreeze(session);
                if (!session.mounted || !isCurrentFrame(session)) return;

                objectState.points = [...simplifiedPoints];
                session.needsRestore = true;
                await updateState(objectState);
                // A final save already in flight completes the commit, even after unmount.
                session.phase = SimplifyState.FINISHED;
                if (session.mounted) close(objectState.clientID as number);
            } catch (error) {
                await restore(session);
                if (session.mounted) close(objectState.clientID as number);
                throw error;
            } finally {
                // An interrupted Apply still finishes cleanup, even if navigation tried to cancel it mid-flight.
                if (session.phase === SimplifyState.FINISHING) {
                    try {
                        await restore(session);
                    } finally {
                        if (session.mounted) close(objectState.clientID as number);
                    }
                }
            }
        });
    }, [enqueue, isCurrentFrame, restore, unfreeze]);

    const updatePreview = useCallback(async (points: number[]): Promise<void> => {
        const session = sessionRef.current;
        if (!session || !session.mounted || session.phase !== SimplifyState.ACTIVE || !isCurrentFrame(session)) return;
        await enqueue(session, async (): Promise<void> => {
            if (!session.mounted || session.phase !== SimplifyState.ACTIVE || !isCurrentFrame(session)) return;
            const { objectState, updateState } = session;
            session.needsRestore = true;
            objectState.points = [...points];
            await updateState(objectState);
        });
    }, [enqueue, isCurrentFrame]);

    useEffect((): (() => void) => {
        const currentProps = propsRef.current;
        const {
            objectState, canvasInstance, activateObject, jobInstance, close,
        } = currentProps;
        const session: SimplifySession = {
            mounted: true,
            phase: SimplifyState.INITIALIZING,
            frozen: false,
            needsRestore: false,
            pending: Promise.resolve(),
            // Track client IDs persist across frames; all mutations must use the originating state.
            objectState,
            jobInstance,
            updateState: currentProps.updateState,
            close,
            frameNumber: objectState.frame,
            originalPoints: [...(currentProps.originalPoints || objectState.points || [])],
        };
        sessionRef.current = session;
        const previousCompletion = sessionCompletionByJob.get(jobInstance);
        let completeSession: (() => void) | undefined;
        const completion = new Promise<void>((resolve) => {
            completeSession = resolve;
        });
        const queuedCompletion = (previousCompletion || Promise.resolve()).then(() => completion);
        sessionCompletionByJob.set(jobInstance, queuedCompletion);

        enqueue(session, async (): Promise<void> => {
            // Even superseded sessions wait, keeping subsequent sessions behind the same cleanup barrier.
            await previousCompletion;
            if (!session.mounted || session.phase !== SimplifyState.INITIALIZING || !isCurrentFrame(session)) return;
            if (![ShapeType.POLYGON, ShapeType.POLYLINE].includes(objectState.shapeType)) {
                close(objectState.clientID as number);
                return;
            }
            activateObject(objectState.clientID as number);
            if (canvasInstance instanceof Canvas && canvasInstance.mode() !== CanvasMode.IDLE) {
                canvasInstance.cancel();
            }
            try {
                if (previousCompletion) {
                    const states = await jobInstance.annotations.get(session.frameNumber, false, []);
                    if (!session.mounted || session.phase !== SimplifyState.INITIALIZING ||
                        !isCurrentFrame(session)) return;
                    const restoredState = states.find((state) => state.clientID === objectState.clientID);
                    if (!restoredState) {
                        close(objectState.clientID as number);
                        return;
                    }
                    // Returning to an object can carry a snapshot taken before its old preview was restored.
                    session.originalPoints = [...(restoredState.points || [])];
                    objectState.points = [...session.originalPoints];
                }
                await jobInstance.actions.freeze(true);
                session.frozen = true;
                if (session.mounted && session.phase === SimplifyState.INITIALIZING && isCurrentFrame(session)) {
                    session.phase = SimplifyState.ACTIVE;
                    setControlsVisible(true);
                }
            } catch (error: unknown) {
                notification.error({
                    message: 'Could not initialize simplification',
                    description: <CVATMarkdown>{error instanceof Error ? error.message : String(error)}</CVATMarkdown>,
                    duration: null,
                });
                try {
                    await unfreeze(session);
                } finally {
                    session.phase = SimplifyState.FINISHED;
                    if (session.mounted) close(objectState.clientID as number);
                }
            }
        });

        return (): void => {
            session.mounted = false;
            if (session.phase !== SimplifyState.FINISHED) {
                session.phase = SimplifyState.FINISHING;
                close(objectState.clientID as number);
            }
            // Wait for freeze/preview/Apply to settle before restoring and releasing history.
            enqueue(session, async (): Promise<void> => {
                try {
                    await restore(session);
                } finally {
                    completeSession?.();
                    if (sessionCompletionByJob.get(jobInstance) === queuedCompletion) {
                        sessionCompletionByJob.delete(jobInstance);
                    }
                }
            });
        };
    }, [enqueue, isCurrentFrame, restore, unfreeze]);

    useEffect((): void => {
        const session = sessionRef.current;
        if (session && (session.frameNumber !== props.frameNumber || session.jobInstance !== props.jobInstance)) {
            cancel();
        }
    }, [cancel, props.frameNumber, props.jobInstance]);

    useEffect((): void => {
        if (!controlsVisible) setApproxPolyAccuracy(props.defaultApproxPolyAccuracy);
    }, [controlsVisible, props.defaultApproxPolyAccuracy]);

    return {
        visible: controlsVisible,
        approxPolyAccuracy,
        onChangeAccuracy: setApproxPolyAccuracy,
        apply,
        cancel,
        updatePreview,
    };
}

function PolySimplifySession(props: SessionProps): JSX.Element | null {
    const { visible, ...controls } = usePolySimplifySession(props);
    return visible ? (
        <PolySimplifyControl
            objectState={props.objectState}
            approxPolyAccuracy={controls.approxPolyAccuracy}
            repeatDrawShapeShortcut={props.repeatDrawShapeShortcut}
            onChangeAccuracy={controls.onChangeAccuracy}
            onApply={controls.apply}
            onCancel={controls.cancel}
            onUpdatePreview={controls.updatePreview}
        />
    ) : null;
}

function PolySimplifyController(props: Props): JSX.Element | null {
    const { objectState, jobInstance } = props;
    return objectState && jobInstance ? (
        <PolySimplifySession
            {...props}
            key={`${jobInstance.id}-${objectState.clientID}`}
            objectState={objectState}
            jobInstance={jobInstance}
        />
    ) : null;
}

function makeMapStateToProps(): (state: CombinedState) => StateToProps {
    let previousStates: ObjectState[] | null = null;
    let previousClientID: number | null = null;
    let previousMatch: ObjectState | null = null;

    return (state: CombinedState): StateToProps => {
        const {
            annotation: {
                simplify: { objectState: requestedState, originalPoints },
                annotations: { states },
                job: { instance: jobInstance },
                canvas: { instance: canvasInstance },
                player: { frame: { number: frameNumber } },
            },
            settings: { workspace: { defaultApproxPolyAccuracy } },
            shortcuts: { keyMap },
        } = state;

        if (!requestedState) {
            previousStates = null;
            previousClientID = null;
            previousMatch = null;
        } else if (states !== previousStates || requestedState.clientID !== previousClientID) {
            previousStates = states;
            previousClientID = requestedState.clientID;
            previousMatch = typeof requestedState.clientID === 'number' ?
                states.find((objectState) => objectState.clientID === requestedState.clientID) || null : null;
        }

        return {
            objectState: requestedState ? previousMatch || requestedState : null,
            originalPoints,
            jobInstance: jobInstance as Job | null,
            canvasInstance: canvasInstance as Canvas | Canvas3d | null,
            frameNumber,
            defaultApproxPolyAccuracy,
            repeatDrawShapeShortcut: keyMap.SWITCH_DRAW_MODE_STANDARD_CONTROLS,
        };
    };
}

function mapDispatchToProps(dispatch: ThunkDispatch): DispatchToProps {
    return {
        activateObject(clientID: number): void {
            dispatch(activateObjectAction(clientID, null, null));
        },
        updateState(objectState: ObjectState): Promise<void> {
            return dispatch(updateAnnotationsAsync([objectState]));
        },
        close(clientID: number): void {
            dispatch((innerDispatch, getState): void => {
                if (getState().annotation.simplify.objectState?.clientID === clientID) {
                    innerDispatch(switchSimplifyVisibilityAction(null));
                }
            });
        },
    };
}

export default connect<StateToProps, DispatchToProps, Record<string, unknown>, CombinedState>(
    makeMapStateToProps,
    mapDispatchToProps,
)(PolySimplifyController);
