// Copyright (C) 2021-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useCallback } from 'react';
import Text from 'antd/lib/typography/Text';
import Collapse from 'antd/lib/collapse';

import ObjectButtonsContainer from 'containers/annotation-page/standard-workspace/objects-side-bar/object-buttons';
import ItemDetailsContainer from 'containers/annotation-page/standard-workspace/objects-side-bar/object-item-details';
import { ColorBy } from 'reducers';
import { ObjectState, ObjectType, ShapeType } from 'cvat-core-wrapper';
import { isMultiSelectObjectModifierPressed } from 'utils/multi-selection';
import type { OrientationAngle } from 'utils/change-object-orientation';
import ObjectItemElementComponent from './object-item-element';
import ItemBasics from './object-item-basics';

const INTERACTIVE_ELEMENT_SELECTOR = 'a, button, input, textarea, [role="button"], .ant-select, .anticon';

interface Props {
    objectState: ObjectState;
    normalizedKeyMap: Record<string, string>;
    activated: boolean;
    multiSelected: boolean;
    selectionActive: boolean;
    multiSelectionSupported: boolean;
    objectType: ObjectType;
    shapeType: ShapeType;
    clientID: number;
    serverID: number | null;
    labelID: number;
    isGroundTruth: boolean;
    locked: boolean;
    elements: ObjectState[];
    color: string;
    colorBy: ColorBy;
    labels: any[];
    attributes: any[];
    jobInstance: any;
    zLayerDragProps?: React.HTMLAttributes<HTMLElement>;
    zLayerDragging?: boolean;
    partsExpanded?: boolean;
    onPartsExpandedChange?(clientID: number, expanded: boolean): void;
    zOrder: number;
    activate(activeElementID?: number): void;
    activateSingle(): void;
    toggleSelection(): void;
    selectRange(): void;
    focusAndExpand(): void;
    copy(): void;
    propagate(): void;
    switchOrientation(): void;
    changeOrientation(degrees: OrientationAngle): void;
    createURL(): void;
    toBackground(): void;
    toForeground(): void;
    toOneLayerBackward(): void;
    toOneLayerForward(): void;
    toSpecificLayer(zOrder: number): void;
    remove(): void;
    changeLabel(label: any): void;
    changeColor(color: string): void;
    smartFit?: () => void;
    resetCuboidPerspective(): void;
    runAnnotationAction(): void;
    edit(): void;
    slice(): void;
    simplify(): void;
}

function ObjectItemComponent(props: Props): JSX.Element {
    const {
        objectState,
        activated,
        multiSelected,
        selectionActive,
        multiSelectionSupported,
        objectType,
        shapeType,
        clientID,
        serverID,
        locked,
        labelID,
        color,
        colorBy,
        elements,
        partsExpanded,
        onPartsExpandedChange,
        labels,
        zLayerDragProps,
        zLayerDragging,
        zOrder,
        normalizedKeyMap,
        isGroundTruth,
        activate,
        activateSingle,
        toggleSelection,
        selectRange,
        focusAndExpand,
        copy,
        propagate,
        createURL,
        switchOrientation,
        changeOrientation,
        toBackground,
        toForeground,
        toOneLayerForward,
        toOneLayerBackward,
        toSpecificLayer,
        remove,
        changeLabel,
        changeColor,
        smartFit,
        resetCuboidPerspective,
        runAnnotationAction,
        edit,
        slice,
        simplify,
        jobInstance,
    } = props;

    const type =
        objectType === ObjectType.TAG ?
            ObjectType.TAG.toUpperCase() :
            `${shapeType.toUpperCase()} ${objectType.toUpperCase()}`;

    let className = !activated ?
        `cvat-objects-sidebar-state-item${zLayerDragging ? ' cvat-objects-sidebar-state-item-dragging' : ''}` :
        `cvat-objects-sidebar-state-item cvat-objects-sidebar-state-active-item${
            zLayerDragging ? ' cvat-objects-sidebar-state-item-dragging' : ''
        }`;
    if (multiSelected) {
        className += ' cvat-objects-sidebar-state-item-multi-selected';
    }

    const activateState = useCallback((event: React.MouseEvent): void => {
        if (!selectionActive && !(multiSelectionSupported && isMultiSelectObjectModifierPressed(event))) {
            activate();
        }
    }, [activate, multiSelectionSupported, selectionActive]);
    const activateAfterElement = useCallback((): void => activate(), [activate]);

    const onMouseDown = useCallback((event: React.MouseEvent): void => {
        if (event.button === 0) {
            const interactiveElement = (event.target as Element).closest(INTERACTIVE_ELEMENT_SELECTOR);
            const rangeModifier = multiSelectionSupported && event.shiftKey &&
                !event.ctrlKey && !event.altKey && !event.metaKey;
            const objectModifier = multiSelectionSupported && isMultiSelectObjectModifierPressed(event);
            if (!interactiveElement && objectType === ObjectType.TAG && (rangeModifier || objectModifier)) {
                event.preventDefault();
                event.stopPropagation();
            } else if (!interactiveElement && rangeModifier) {
                event.preventDefault();
                event.stopPropagation();
                selectRange();
            } else if (!interactiveElement && objectModifier) {
                event.preventDefault();
                event.stopPropagation();
                toggleSelection();
            } else if (!interactiveElement && selectionActive) {
                event.preventDefault();
                event.stopPropagation();
                activateSingle();
            }
        }
    }, [activateSingle, multiSelectionSupported, objectType, selectRange, selectionActive, toggleSelection]);

    const onKeyDown = useCallback((event: React.KeyboardEvent): void => {
        if (multiSelectionSupported && ['Enter', ' '].includes(event.key) &&
            isMultiSelectObjectModifierPressed(event)) {
            event.preventDefault();
            event.stopPropagation();
            if (objectType !== ObjectType.TAG) {
                toggleSelection();
            }
        }
    }, [multiSelectionSupported, objectType, toggleSelection]);

    const activeParts = partsExpanded ? ['elements'] : [];
    return (
        <div style={{ display: 'flex', marginBottom: '1px' }}>
            <div
                {...zLayerDragProps}
                role='option'
                aria-selected={multiSelected}
                tabIndex={0}
                onMouseEnter={activateState}
                onMouseDown={onMouseDown}
                onKeyDown={onKeyDown}
                onDoubleClick={focusAndExpand}
                id={`cvat-objects-sidebar-state-item-${clientID}`}
                className={`${className}${zLayerDragProps ? ' cvat-objects-sidebar-state-item-draggable' : ''}`}
                style={{ '--state-item-background': `${color}` } as React.CSSProperties}
            >
                <ItemBasics
                    jobInstance={jobInstance}
                    serverID={serverID}
                    clientID={clientID}
                    labelID={labelID}
                    labels={labels}
                    shapeType={shapeType}
                    objectType={objectType}
                    color={color}
                    colorBy={colorBy}
                    type={type}
                    locked={locked}
                    isGroundTruth={isGroundTruth}
                    copyShortcut={normalizedKeyMap.COPY_SHAPE}
                    pasteShortcut={normalizedKeyMap.PASTE_SHAPE}
                    propagateShortcut={normalizedKeyMap.PROPAGATE_OBJECT}
                    toBackgroundShortcut={normalizedKeyMap.TO_BACKGROUND}
                    toForegroundShortcut={normalizedKeyMap.TO_FOREGROUND}
                    toOneLayerBackwardShortcut={normalizedKeyMap.TO_ONE_LAYER_BACKWARD}
                    toOneLayerForwardShortcut={normalizedKeyMap.TO_ONE_LAYER_FORWARD}
                    zOrder={zOrder}
                    removeShortcut={normalizedKeyMap.DELETE_OBJECT_STANDARD_WORKSPACE}
                    changeColorShortcut={normalizedKeyMap.CHANGE_OBJECT_COLOR}
                    sliceShortcut={normalizedKeyMap.SWITCH_SLICE_MODE}
                    runAnnotationsActionShortcut={normalizedKeyMap.RUN_ANNOTATIONS_ACTION}
                    changeLabel={changeLabel}
                    changeColor={changeColor}
                    copy={copy}
                    remove={remove}
                    propagate={propagate}
                    createURL={createURL}
                    switchOrientation={switchOrientation}
                    changeOrientation={changeOrientation}
                    toBackground={toBackground}
                    toForeground={toForeground}
                    toOneLayerBackward={toOneLayerBackward}
                    toOneLayerForward={toOneLayerForward}
                    toSpecificLayer={toSpecificLayer}
                    smartFit={smartFit}
                    smartFitShortcut={normalizedKeyMap.SMART_FIT_CUBOID}
                    resetCuboidPerspective={resetCuboidPerspective}
                    edit={edit}
                    slice={slice}
                    simplify={simplify}
                    runAnnotationAction={runAnnotationAction}
                />
                <ObjectButtonsContainer objectState={objectState} />
                <ItemDetailsContainer
                    readonly={locked}
                    objectState={objectState}
                />
                {!!elements.length && (
                    <Collapse
                        className='cvat-objects-sidebar-state-item-elements-collapse'
                        activeKey={partsExpanded === undefined ? undefined : activeParts}
                        onChange={(keys): void => onPartsExpandedChange?.(clientID, keys.includes('elements'))}
                        items={[{
                            key: 'elements',
                            label: <Text style={{ fontSize: 10 }} type='secondary'>PARTS</Text>,
                            children: elements.map((element: ObjectState) => (
                                <ObjectItemElementComponent
                                    key={element.clientID}
                                    parentID={clientID}
                                    element={element}
                                    onMouseLeave={activateAfterElement}
                                />
                            )),
                        }]}
                    />
                )}
            </div>
        </div>
    );
}

export default React.memo(ObjectItemComponent);
