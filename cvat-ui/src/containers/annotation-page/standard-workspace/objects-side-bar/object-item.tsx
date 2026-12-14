// Copyright (C) 2021-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import { connect } from 'react-redux';

import {
    updateAnnotationsAsync,
    changeFrameAsync,
    changeGroupColorAsync,
    pasteShapeAsync,
    updateActiveControl as updateActiveControlAction,
    copyShape as copyShapeAction,
    activateObject as activateObjectAction,
    switchPropagateVisibility as switchPropagateVisibilityAction,
    switchSimplifyVisibility as switchSimplifyVisibilityAction,
    removeObject as removeObjectAction,
    collapseObjectItems,
    selectObjectsAsync,
} from 'actions/annotation-actions';
import {
    ActiveControl, CombinedState, ColorBy, Workspace, isMultiSelectionSupported,
} from 'reducers';
import { openAnnotationsActionModal } from 'components/annotation-page/annotations-actions/annotations-actions-modal';
import ObjectStateItemComponent from 'components/annotation-page/standard-workspace/objects-side-bar/object-item';
import { getObjectStateColor } from 'components/annotation-page/standard-workspace/objects-side-bar/shared';
import openCVWrapper from 'utils/opencv-wrapper/opencv-wrapper';
import { shift } from 'utils/math';
import {
    Label, ObjectState, Attribute, Job, ShapeType, ObjectType,
} from 'cvat-core-wrapper';
import { Canvas, CanvasMode } from 'cvat-canvas-wrapper';
import { Canvas3d } from 'cvat-canvas3d-wrapper';
import { filterApplicableLabels } from 'utils/filter-applicable-labels';
import { toClipboard } from 'utils/to-clipboard';
import changeObjectOrientation, { type OrientationAngle } from 'utils/change-object-orientation';
import { focusObject } from 'utils/annotation';

interface OwnProps {
    objectState: ObjectState;
    visibleObjectIDs: number[];
    visibleSkeletonElements?: Record<number, number[]>;
    zLayerDragProps?: React.HTMLAttributes<HTMLElement>;
    zLayerDragging?: boolean;
    partsExpanded?: boolean;
    onPartsExpandedChange?(clientID: number, expanded: boolean): void;
}

interface StateToProps {
    editingStateID: number | null;
    labels: Label[];
    attributes: Attribute[];
    jobInstance: Job;
    frameNumber: number;
    activated: boolean;
    multiSelected: boolean;
    multiSelectionSupported: boolean;
    selectedStatesID: number[];
    colorBy: ColorBy;
    ready: boolean;
    activeControl: ActiveControl;
    minZLayer: number;
    maxZLayer: number;
    normalizedKeyMap: Record<string, string>;
    canvasInstance: Canvas | Canvas3d;
    focusedObjectPadding: number;
    workspace: Workspace;
}

interface DispatchToProps {
    changeFrame(frame: number): void;
    updateState(objectState: ObjectState): void;
    activateObject: (activatedStateID: number | null, activatedElementID: number | null) => void;
    removeObject: (objectState: ObjectState) => void;
    copyShape: (objectState: ObjectState) => void;
    switchPropagateVisibility: (visible: boolean) => void;
    switchSimplifyVisibility: (clientID: number | null) => void;
    changeGroupColor(group: number, color: string): void;
    updateActiveControl(activeControl: ActiveControl): void;
    expandObject(objectState: ObjectState): void;
    selectObjects(selectedStatesID: number[]): void;
}

function mapStateToProps(state: CombinedState, own: OwnProps): StateToProps {
    const {
        annotation: {
            annotations: {
                activatedStateID,
                selectedStatesID,
                zLayer: { min: minZLayer, max: maxZLayer },
            },
            job: { attributes: jobAttributes, instance: jobInstance, labels },
            player: {
                frame: { number: frameNumber },
            },
            canvas: { instance: canvasInstance, ready, activeControl },
            editing: { objectState: editingState },
            workspace,
        },
        settings: {
            shapes: { colorBy },
            workspace: { focusedObjectPadding },
        },
        shortcuts: { normalizedKeyMap },
    } = state;

    const { objectState, visibleObjectIDs } = own;
    const clientID = objectState.clientID as number;
    const multiSelectionSupported = !!visibleObjectIDs.length && isMultiSelectionSupported(workspace);

    return {
        editingStateID: editingState?.clientID ?? null,
        attributes: jobAttributes[objectState.label.id as number],
        labels,
        ready,
        activeControl,
        colorBy,
        jobInstance,
        frameNumber,
        activated: activatedStateID === clientID,
        multiSelected: multiSelectionSupported && selectedStatesID.includes(clientID),
        multiSelectionSupported,
        selectedStatesID,
        minZLayer,
        maxZLayer,
        normalizedKeyMap,
        canvasInstance: canvasInstance as Canvas | Canvas3d,
        focusedObjectPadding,
        workspace,
    };
}

function mapDispatchToProps(dispatch: any): DispatchToProps {
    return {
        changeFrame(frame: number): void {
            dispatch(changeFrameAsync(frame));
        },
        updateState(state: any): Promise<void> {
            return dispatch(updateAnnotationsAsync([state]));
        },
        activateObject(activatedStateID: number | null): void {
            dispatch(activateObjectAction(activatedStateID, null, null));
        },
        removeObject(objectState: any): void {
            dispatch(removeObjectAction(objectState, false));
        },
        copyShape(objectState: any): void {
            dispatch(copyShapeAction(objectState));
            dispatch(pasteShapeAsync());
        },
        switchPropagateVisibility(visible: boolean): void {
            dispatch(switchPropagateVisibilityAction(visible));
        },
        switchSimplifyVisibility(clientID: number | null): void {
            dispatch(switchSimplifyVisibilityAction(clientID));
        },
        changeGroupColor(group: number, color: string): void {
            dispatch(changeGroupColorAsync(group, color));
        },
        updateActiveControl(activeControl: ActiveControl): void {
            dispatch(updateActiveControlAction(activeControl));
        },
        expandObject(objectState: ObjectState): void {
            dispatch(collapseObjectItems([objectState], false));
        },
        selectObjects(selectedStatesID: number[]): void {
            dispatch(selectObjectsAsync(selectedStatesID));
        },
    };
}

type Props = StateToProps & DispatchToProps & OwnProps;
interface State {
    labels: Label[];
}

class ObjectItemContainer extends React.PureComponent<Props, State> {
    public constructor(props: Props) {
        super(props);
        this.state = {
            labels: props.labels,
        };
    }

    public static getDerivedStateFromProps(props: Readonly<Props>, state: Readonly<State>): State | null {
        const { objectState, labels } = props;
        const applicableLabels = filterApplicableLabels(objectState, labels);
        if (state.labels.length !== applicableLabels.length ||
            state.labels.some((label, idx) => label.id !== applicableLabels[idx].id)) {
            return {
                ...state,
                labels: applicableLabels,
            };
        }

        return null;
    }

    private copy = (): void => {
        const { objectState, copyShape } = this.props;
        copyShape(objectState);
    };

    private propagate = (): void => {
        const { switchPropagateVisibility } = this.props;
        switchPropagateVisibility(true);
    };

    private edit = (): void => {
        const {
            objectState, editingStateID, canvasInstance, updateActiveControl,
        } = this.props;

        if (canvasInstance instanceof Canvas &&
            [ShapeType.POLYGON, ShapeType.MASK].includes(objectState.shapeType)
        ) {
            const mode = canvasInstance.mode();
            const isEditingSameObject = mode === CanvasMode.EDIT && editingStateID === objectState.clientID;
            if (mode !== CanvasMode.IDLE && !isEditingSameObject) {
                canvasInstance.cancel();
            }

            updateActiveControl(ActiveControl.EDIT);
            canvasInstance.edit({ enabled: true, state: objectState });
        }
    };

    private slice = async (): Promise<void> => {
        const {
            objectState, canvasInstance, updateActiveControl,
        } = this.props;

        if (canvasInstance instanceof Canvas &&
            [ShapeType.POLYGON, ShapeType.MASK].includes(objectState.shapeType)
        ) {
            if (canvasInstance.mode() !== CanvasMode.IDLE) {
                canvasInstance.cancel();
            }

            updateActiveControl(ActiveControl.SLICE);
            canvasInstance.slice({
                enabled: true,
                getContour: openCVWrapper.getContourFromState,
                clientID: objectState.clientID as number,
            });
        }
    };

    private requestSimplification = (): void => {
        const { objectState, switchSimplifyVisibility } = this.props;
        switchSimplifyVisibility(objectState.clientID as number);
    };

    private remove = (): void => {
        const {
            objectState, removeObject,
        } = this.props;

        removeObject(objectState);
    };

    private createURL = (): void => {
        const { objectState, frameNumber } = this.props;
        const { origin, pathname } = window.location;

        const search = `frame=${frameNumber}&type=${objectState.objectType}&serverID=${objectState.serverID}`;
        const url = `${origin}${pathname}?${search}`;

        toClipboard(url);
    };

    private switchOrientation = (): void => {
        const { objectState, updateState } = this.props;

        if (objectState.shapeType === ShapeType.CUBOID) {
            this.switchCuboidOrientation();
            return;
        }

        if ([ShapeType.POLYGON, ShapeType.POLYLINE].includes(objectState.shapeType)) {
            const reducedPoints = (objectState.points as number[]).reduce(
                (acc: number[][], _: number, index: number, array: number[]): number[][] => {
                    if (index % 2) {
                        acc.push([array[index - 1], array[index]]);
                    }

                    return acc;
                },
                [],
            );

            if (objectState.shapeType === ShapeType.POLYGON) {
                objectState.points = reducedPoints.slice(0, 1).concat(reducedPoints.reverse().slice(0, -1)).flat();
                updateState(objectState);
            } else if (objectState.shapeType === ShapeType.POLYLINE) {
                objectState.points = reducedPoints.reverse().flat();
                updateState(objectState);
            }
        }
    };

    private changeOrientation = (degrees: OrientationAngle): void => {
        const { objectState } = this.props;
        if (changeObjectOrientation(objectState, degrees)) {
            this.commit();
        }
    };

    private toBackground = (): void => {
        const { objectState, minZLayer } = this.props;

        objectState.zOrder = minZLayer - 1;
        this.commit();
    };

    private toForeground = (): void => {
        const { objectState, maxZLayer } = this.props;

        objectState.zOrder = maxZLayer + 1;
        this.commit();
    };

    private readonly toOneLayerBackward = (): void => {
        const { objectState } = this.props;

        objectState.zOrder -= 1;
        this.commit();
    };

    private readonly toOneLayerForward = (): void => {
        const { objectState } = this.props;

        objectState.zOrder += 1;
        this.commit();
    };

    private readonly toSpecificLayer = (zOrder: number): void => {
        const { objectState } = this.props;

        objectState.zOrder = zOrder;
        this.commit();
    };

    private activate = (activeElementID?: number): void => {
        const {
            objectState, ready, activeControl, activateObject,
        } = this.props;

        if (ready && activeControl === ActiveControl.CURSOR) {
            activateObject(
                objectState.clientID,
                (Number.isInteger(activeElementID) ? activeElementID : null) as number | null,
            );
        }
    };

    private activateSingle = (): void => {
        const {
            objectState, ready, activeControl, activateObject, selectObjects,
            updateActiveControl, canvasInstance,
        } = this.props;
        if (!ready) return;

        if (canvasInstance instanceof Canvas && activeControl === ActiveControl.SELECT) {
            canvasInstance.selectObjects({ enabled: false });
            updateActiveControl(ActiveControl.CURSOR);
        }
        selectObjects([]);
        activateObject(objectState.clientID, null);
    };

    private toggleSelection = (): void => {
        const {
            objectState, selectedStatesID, selectObjects,
        } = this.props;
        if (objectState.objectType === ObjectType.TAG) return;
        const clientID = objectState.clientID as number;
        const nextSelection = selectedStatesID.includes(clientID) ?
            selectedStatesID.filter((selectedClientID: number): boolean => selectedClientID !== clientID) :
            [...selectedStatesID, clientID];

        selectObjects(nextSelection);
    };

    private selectRange = (): void => {
        const {
            objectState, selectedStatesID, visibleObjectIDs, selectObjects,
        } = this.props;
        if (objectState.objectType === ObjectType.TAG) return;
        const clientID = objectState.clientID as number;
        const anchorID = [...selectedStatesID].reverse().find(
            (id: number): boolean => visibleObjectIDs.includes(id),
        );

        if (typeof anchorID !== 'number') {
            selectObjects([...selectedStatesID, clientID]);
            return;
        }

        const from = visibleObjectIDs.indexOf(anchorID);
        const to = visibleObjectIDs.indexOf(clientID);
        if (from === -1 || to === -1) {
            selectObjects([...selectedStatesID, clientID]);
            return;
        }
        const range = visibleObjectIDs.slice(Math.min(from, to), Math.max(from, to) + 1);
        const nextSelection = [...new Set([
            ...selectedStatesID.filter((id: number): boolean => id !== clientID),
            ...range.filter((id: number): boolean => id !== clientID),
            clientID,
        ])];
        selectObjects(nextSelection);
    };

    private focusAndExpand = (): void => {
        const {
            objectState, canvasInstance, focusedObjectPadding, expandObject,
        } = this.props;

        focusObject(objectState, canvasInstance, focusedObjectPadding);
        expandObject(objectState);
    };

    private changeColor = (color: string): void => {
        const { objectState, colorBy, changeGroupColor } = this.props;

        if (colorBy === ColorBy.INSTANCE) {
            objectState.color = color;
            this.commit();
        } else if (colorBy === ColorBy.GROUP && objectState.group) {
            changeGroupColor(objectState.group.id, color);
        }
    };

    private changeLabel = (label: any): void => {
        const { objectState } = this.props;
        objectState.label = label;
        this.commit();
    };

    private switchCuboidOrientation = (): void => {
        function cuboidOrientationIsLeft(points: number[]): boolean {
            return points[12] > points[0];
        }

        const { objectState } = this.props;

        if (objectState.shapeType === ShapeType.CUBOID) {
            const points = objectState.points as number[];
            this.resetCuboidPerspective(false);
            objectState.points = shift(points, cuboidOrientationIsLeft(points) ? 4 : -4);
            this.commit();
        }
    };

    private resetCuboidPerspective = (commit = true): void => {
        function cuboidOrientationIsLeft(points: number[]): boolean {
            return points[12] > points[0];
        }
        const { objectState } = this.props;

        if (objectState.shapeType === ShapeType.CUBOID) {
            const points = objectState.points as number[];
            const minD = {
                x: (points[6] - points[2]) * 0.001,
                y: (points[3] - points[1]) * 0.001,
            };

            if (cuboidOrientationIsLeft(points)) {
                points[14] = points[10] + points[2] - points[6] + minD.x;
                points[15] = points[11] + points[3] - points[7];
                points[8] = points[10] + points[4] - points[6];
                points[9] = points[11] + points[5] - points[7] + minD.y;
                points[12] = points[14] + points[0] - points[2];
                points[13] = points[15] + points[1] - points[3] + minD.y;
            } else {
                points[10] = points[14] + points[6] - points[2] - minD.x;
                points[11] = points[15] + points[7] - points[3];
                points[12] = points[14] + points[0] - points[2];
                points[13] = points[15] + points[1] - points[3] + minD.y;
                points[8] = points[12] + points[4] - points[0] - minD.x;
                points[9] = points[13] + points[5] - points[1];
            }

            objectState.points = points;
            if (commit) this.commit();
        }
    };

    private smartFit = (): void => {
        const { canvasInstance, objectState } = this.props;
        if (canvasInstance instanceof Canvas3d) canvasInstance.smartFit(objectState.clientID);
    };

    private runAnnotationAction = (): void => {
        const { objectState } = this.props;
        openAnnotationsActionModal({ defaultObjectState: objectState });
    };

    private commit(): void {
        const { objectState, updateState } = this.props;
        updateState(objectState);
    }

    public render(): JSX.Element {
        const { labels } = this.state;
        const {
            objectState,
            attributes,
            activated,
            multiSelected,
            multiSelectionSupported,
            selectedStatesID,
            colorBy,
            normalizedKeyMap,
            jobInstance,
            workspace,
            zLayerDragProps,
            zLayerDragging,
            visibleSkeletonElements = {},
            partsExpanded,
            onPartsExpandedChange,
        } = this.props;
        const visibleElementsIds = visibleSkeletonElements[objectState.clientID as number];
        const { elements: allElements } = objectState;
        let elements = allElements;
        if (visibleElementsIds && elements.length) {
            const elementsByID = new Map(elements.map((element) => [element.clientID, element]));
            elements = visibleElementsIds
                .map((clientID) => elementsByID.get(clientID))
                .filter((element): element is ObjectState => !!element);
        }

        return (
            <ObjectStateItemComponent
                objectState={objectState}
                jobInstance={jobInstance}
                zLayerDragProps={zLayerDragProps}
                zLayerDragging={zLayerDragging}
                activated={activated}
                multiSelected={multiSelected}
                selectionActive={multiSelectionSupported && selectedStatesID.length > 0}
                multiSelectionSupported={multiSelectionSupported}
                objectType={objectState.objectType}
                shapeType={objectState.shapeType}
                clientID={objectState.clientID as number}
                serverID={objectState.serverID}
                locked={objectState.lock}
                labelID={objectState.label.id as number}
                isGroundTruth={objectState.isGroundTruth}
                color={getObjectStateColor(objectState, colorBy).rgbComponents()}
                attributes={attributes}
                elements={elements}
                partsExpanded={partsExpanded}
                onPartsExpandedChange={onPartsExpandedChange}
                normalizedKeyMap={normalizedKeyMap}
                labels={labels}
                colorBy={colorBy}
                activate={this.activate}
                activateSingle={this.activateSingle}
                toggleSelection={this.toggleSelection}
                selectRange={this.selectRange}
                focusAndExpand={this.focusAndExpand}
                remove={this.remove}
                copy={this.copy}
                createURL={this.createURL}
                propagate={this.propagate}
                switchOrientation={this.switchOrientation}
                changeOrientation={this.changeOrientation}
                toBackground={this.toBackground}
                toForeground={this.toForeground}
                toOneLayerBackward={this.toOneLayerBackward}
                toOneLayerForward={this.toOneLayerForward}
                toSpecificLayer={this.toSpecificLayer}
                zOrder={objectState.zOrder}
                changeColor={this.changeColor}
                changeLabel={this.changeLabel}
                edit={this.edit}
                slice={this.slice}
                simplify={this.requestSimplification}
                smartFit={workspace === Workspace.STANDARD3D ? this.smartFit : undefined}
                resetCuboidPerspective={this.resetCuboidPerspective}
                runAnnotationAction={this.runAnnotationAction}
            />
        );
    }
}

export default connect<StateToProps, DispatchToProps, OwnProps, CombinedState>(
    mapStateToProps,
    mapDispatchToProps,
)(ObjectItemContainer);
