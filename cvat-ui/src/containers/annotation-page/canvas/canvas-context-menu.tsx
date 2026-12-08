// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';

import { connect } from 'react-redux';
import {
    CombinedState, ContextMenuType, NewIssueSource, Workspace,
} from 'reducers';

import CanvasContextMenuComponent, {
    REVIEW_CONTEXT_SUBMENU_CLASS,
} from 'components/annotation-page/canvas/views/canvas2d/canvas-context-menu';
import { copyShape, pasteShapeAsync, updateCanvasContextMenu } from 'actions/annotation-actions';
import { reviewActions, finishIssueAsync } from 'actions/review-actions';
import { ThunkDispatch } from 'utils/redux';
import { getQuickIssuePresets, QuickIssueMenuItem } from 'utils/review/quick-issues';
import { Canvas } from 'cvat-canvas-wrapper';
import { Canvas3d } from 'cvat-canvas3d-wrapper';
import {
    ObjectState, ShapeType, QualityConflict,
} from 'cvat-core-wrapper';

interface StateToProps {
    contextMenuParentID: number | null;
    contextMenuClientID: number | null;
    canvasInstance: Canvas | null;
    objectStates: ObjectState[];
    frameConflicts: QualityConflict[];
    visible: boolean;
    top: number;
    left: number;
    type: ContextMenuType;
    collapsed: boolean | undefined;
    workspace: Workspace;
    latestComments: string[];
    quickIssuePresets: QuickIssueMenuItem[];
    activatedStateID: number | null;
}

interface DispatchToProps {
    onUpdateContextMenu(
        visible: boolean, left: number, top: number,
        pointID: number | null, type?: ContextMenuType,
    ): void;
    onStartIssue(position: number[]): void;
    openIssue(position: number[], message: string): void;
    onCopyObject(objectState: ObjectState): void;
}

function mapStateToProps(state: CombinedState): StateToProps {
    const {
        annotation: {
            annotations: {
                collapsed, states: objectStates, activatedStateID,
            },
            canvas: {
                instance,
                contextMenu: {
                    visible, top, left, type, clientID, parentID,
                },
                ready,
            },
            workspace,
            job: { instance: job },
        },
        review: { latestComments, frameConflicts },
    } = state;

    let objectState = objectStates.find((_state: ObjectState) => {
        if (Number.isInteger(parentID)) return _state.clientID === parentID;
        return _state.clientID === clientID;
    });
    if (Number.isInteger(parentID) && objectState) {
        objectState = objectState.elements.find((_state: ObjectState) => _state.clientID === clientID);
    }

    return {
        contextMenuClientID: clientID,
        contextMenuParentID: parentID,
        collapsed: clientID !== null ? collapsed[clientID] : undefined,
        activatedStateID,
        objectStates,
        canvasInstance: instance instanceof Canvas ? instance : null,
        visible: visible && ready && (
            type === ContextMenuType.CANVAS_SELECTION || (clientID !== null && !!objectState)
        ),
        left,
        top,
        type,
        workspace,
        latestComments,
        quickIssuePresets: getQuickIssuePresets(job?.dimension, objectState),
        frameConflicts,
    };
}

function mapDispatchToProps(dispatch: ThunkDispatch): DispatchToProps {
    function startContextIssue(position: number[], message?: string): void {
        dispatch((innerDispatch, getState) => {
            const { annotation } = getState();
            const { dimension } = annotation.job.instance;
            const { instance } = annotation.canvas;
            const is3D = instance instanceof Canvas3d;
            const source = message === undefined ? NewIssueSource.ISSUE_TOOL : NewIssueSource.QUICK_ISSUE;
            innerDispatch(reviewActions.startIssue(
                position,
                source,
                is3D ? instance.getView() : null,
                dimension,
            ));
            if (message !== undefined) innerDispatch(finishIssueAsync(message));
            innerDispatch(updateCanvasContextMenu(false, 0, 0));
        });
    }

    return {
        onUpdateContextMenu(
            visible: boolean, left: number, top: number,
            pointID: number | null, type?: ContextMenuType,
        ): void {
            dispatch(updateCanvasContextMenu(visible, left, top, pointID, type));
        },
        onStartIssue: startContextIssue,
        openIssue: startContextIssue,
        onCopyObject(objectState: ObjectState): void {
            dispatch(copyShape(objectState));
            dispatch(pasteShapeAsync());
        },
    };
}

type Props = StateToProps & DispatchToProps;

interface State {
    latestLeft: number;
    latestTop: number;
    left: number;
    top: number;
}

class CanvasContextMenuContainer extends React.PureComponent<Props, State> {
    private initialized: HTMLDivElement | null;
    private resizeObserver: ResizeObserver;
    private dragging: boolean;
    private dragInitPosX: number;
    private dragInitPosY: number;

    public constructor(props: Props) {
        super(props);

        this.initialized = null;
        this.dragging = false;
        this.dragInitPosX = 0;
        this.dragInitPosY = 0;
        this.resizeObserver = new ResizeObserver(() => this.updatePositionIfOutOfScreen());
        this.state = {
            latestLeft: 0,
            latestTop: 0,
            left: 0,
            top: 0,
        };
    }

    static getDerivedStateFromProps(props: Readonly<Props>, state: State): State | null {
        if (props.left === state.latestLeft && props.top === state.latestTop) {
            return null;
        }

        return {
            ...state,
            latestLeft: props.left,
            latestTop: props.top,
            top: props.top,
            left: props.left,
        };
    }

    public componentDidMount(): void {
        const { canvasInstance } = this.props;
        this.updatePositionIfOutOfScreen();
        const [element] = window.document.getElementsByClassName('cvat-canvas-context-menu');
        if (element) this.resizeObserver.observe(element);

        window.addEventListener('mousemove', this.moveContextMenu);
        window.addEventListener('pointerdown', this.onOutsidePointerDown, true);
        window.addEventListener('keydown', this.onMenuKeyDown, true);
        if (canvasInstance) {
            canvasInstance.html().addEventListener('mousedown', this.onMouseDownCanvas);
            canvasInstance.html().addEventListener('canvas.clicked', this.onClickCanvas);
            canvasInstance.html().addEventListener('contextmenu', this.onOpenCanvasContextMenu);
            canvasInstance.html().addEventListener('canvas.contextmenu', this.onCanvasPointContextMenu);
            canvasInstance.html().addEventListener(
                'canvas.selectionmenu', this.onCanvasSelectionMenu as EventListener,
            );
        }
    }

    public componentDidUpdate(prevProps: Props): void {
        const { collapsed } = this.props;

        const [element] = window.document.getElementsByClassName('cvat-canvas-context-menu');
        if (collapsed !== prevProps.collapsed && element) {
            element.addEventListener(
                'transitionend',
                () => {
                    this.updatePositionIfOutOfScreen();
                },
                { once: true },
            );
        } else if (element) {
            this.updatePositionIfOutOfScreen();
        }

        if (element && (!this.initialized || this.initialized !== element)) {
            this.resizeObserver.disconnect();
            this.initialized = element as HTMLDivElement;
            this.resizeObserver.observe(this.initialized);

            this.initialized.addEventListener('mousedown', (e: MouseEvent): any => {
                this.dragging = true;
                this.dragInitPosX = e.clientX;
                this.dragInitPosY = e.clientY;
            });

            this.initialized.addEventListener('mouseup', () => {
                this.dragging = false;
            });
        } else if (!element) {
            this.resizeObserver.disconnect();
            this.initialized = null;
        }
    }

    public componentWillUnmount(): void {
        const { canvasInstance } = this.props;
        this.resizeObserver.disconnect();
        window.removeEventListener('mousemove', this.moveContextMenu);
        window.removeEventListener('pointerdown', this.onOutsidePointerDown, true);
        window.removeEventListener('keydown', this.onMenuKeyDown, true);
        if (canvasInstance) {
            canvasInstance.html().removeEventListener('mousedown', this.onMouseDownCanvas);
            canvasInstance.html().removeEventListener('canvas.clicked', this.onClickCanvas);
            canvasInstance.html().removeEventListener('contextmenu', this.onOpenCanvasContextMenu);
            canvasInstance.html().removeEventListener('canvas.contextmenu', this.onCanvasPointContextMenu);
            canvasInstance.html().removeEventListener(
                'canvas.selectionmenu', this.onCanvasSelectionMenu as EventListener,
            );
        }
    }

    private onClickCanvas = (): void => {
        const { visible, onUpdateContextMenu } = this.props;
        if (visible) {
            onUpdateContextMenu(false, 0, 0, null, ContextMenuType.CANVAS_SHAPE);
        }
    };

    private onMouseDownCanvas = (event: MouseEvent): void => {
        if (event.button === 0) {
            this.onClickCanvas();
        }
    };

    private get review3DMenuOpen(): boolean {
        const {
            canvasInstance, visible, workspace, type,
        } = this.props;
        return !canvasInstance && visible && workspace === Workspace.REVIEW && type === ContextMenuType.CANVAS_SHAPE;
    }

    private onOutsidePointerDown = (event: PointerEvent): void => {
        if (!this.review3DMenuOpen || event.button !== 0 || !(event.target instanceof Element)) return;

        if (!event.target.closest(`.cvat-canvas-context-menu, .${REVIEW_CONTEXT_SUBMENU_CLASS}`)) {
            this.onClickCanvas();
        }
    };

    private onMenuKeyDown = (event: KeyboardEvent): void => {
        if (event.key !== 'Escape' || !this.review3DMenuOpen) return;
        event.preventDefault();
        event.stopPropagation();
        this.onClickCanvas();
    };

    private onOpenCanvasContextMenu = (e: MouseEvent): void => {
        const { activatedStateID, onUpdateContextMenu } = this.props;
        if (e.target && !(e.target as HTMLElement).classList.contains('svg_select_points')) {
            onUpdateContextMenu(
                activatedStateID !== null, e.clientX, e.clientY, null, ContextMenuType.CANVAS_SHAPE,
            );
        }
    };

    private onCanvasPointContextMenu = (e: any): void => {
        const { objectStates, activatedStateID, onUpdateContextMenu } = this.props;

        const [state] = objectStates.filter((el: any) => el.clientID === activatedStateID);
        if (![ShapeType.CUBOID, ShapeType.RECTANGLE, ShapeType.MASK].includes(state.shapeType)) {
            onUpdateContextMenu(
                activatedStateID !== null,
                e.detail.mouseEvent.clientX,
                e.detail.mouseEvent.clientY,
                e.detail.pointID,
                ContextMenuType.CANVAS_SHAPE_POINT,
            );
        }
    };

    private onCanvasSelectionMenu = (event: CustomEvent): void => {
        const { onUpdateContextMenu } = this.props;
        if (event.detail.close) {
            onUpdateContextMenu(false, 0, 0, null, ContextMenuType.CANVAS_SELECTION);
        } else {
            onUpdateContextMenu(
                true, event.detail.left, event.detail.top, null, ContextMenuType.CANVAS_SELECTION,
            );
        }
    };

    private moveContextMenu = (e: MouseEvent): void => {
        if (this.dragging) {
            this.setState((state) => {
                const value = {
                    left: state.left + e.clientX - this.dragInitPosX,
                    top: state.top + e.clientY - this.dragInitPosY,
                };

                this.dragInitPosX = e.clientX;
                this.dragInitPosY = e.clientY;

                return value;
            });

            e.preventDefault();
        }
    };

    private updatePositionIfOutOfScreen(): void {
        const { top, left } = this.state;
        const { innerWidth, innerHeight } = window;

        const [element] = window.document.getElementsByClassName('cvat-canvas-context-menu');
        if (element) {
            const height = element.clientHeight;
            const width = element.clientWidth;

            if (top + height > innerHeight || left + width > innerWidth) {
                this.setState({
                    top: top - Math.max(top + height - innerHeight, 0),
                    left: left - Math.max(left + width - innerWidth, 0),
                });
            }
        }
    }

    public render(): JSX.Element | null {
        const { left, top } = this.state;
        const {
            visible,
            contextMenuClientID,
            contextMenuParentID,
            objectStates,
            frameConflicts,
            type,
            workspace,
            latestComments,
            quickIssuePresets,
            onStartIssue,
            openIssue,
            onCopyObject,
        } = this.props;

        return (
            [ContextMenuType.CANVAS_SHAPE, ContextMenuType.CANVAS_SELECTION].includes(type) ? (
                <CanvasContextMenuComponent
                    contextMenuClientID={contextMenuClientID}
                    contextMenuParentID={contextMenuParentID}
                    selection={type === ContextMenuType.CANVAS_SELECTION}
                    left={left}
                    top={top}
                    visible={visible}
                    objectStates={objectStates}
                    frameConflicts={frameConflicts}
                    workspace={workspace}
                    latestComments={latestComments}
                    quickIssuePresets={quickIssuePresets}
                    onStartIssue={onStartIssue}
                    openIssue={openIssue}
                    onCopyObject={onCopyObject}
                />
            ) : null
        );
    }
}

export default connect(mapStateToProps, mapDispatchToProps)(CanvasContextMenuContainer);
