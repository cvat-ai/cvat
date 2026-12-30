// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useCallback } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { shallowEqual } from 'utils/redux';
import Text from 'antd/lib/typography/Text';

import { CombinedState } from 'reducers';
import { ObjectState } from 'cvat-core-wrapper';
import { activateObject } from 'actions/annotation-actions';
import ObjectButtonsContainer from 'containers/annotation-page/standard-workspace/objects-side-bar/object-buttons';
import ItemDetailsContainer from 'containers/annotation-page/standard-workspace/objects-side-bar/object-item-details';
import { getObjectStateColor } from './shared';

interface OwnProps {
    parentID: number;
    element: ObjectState;
    onMouseLeave?: () => void;
}

function ObjectItemElementComponent(props: OwnProps): JSX.Element {
    const {
        element, parentID, onMouseLeave,
    } = props;
    const clientID = element.clientID as number;

    const dispatch = useDispatch();
    const {
        activatedElementId,
        colorBy,
    } = useSelector((state: CombinedState) => ({
        activatedElementId: state.annotation.annotations.activatedElementID,
        colorBy: state.settings.shapes.colorBy,
    }), shallowEqual);

    const activate = useCallback(() => {
        dispatch(activateObject(parentID, clientID, null));
    }, [parentID, clientID]);

    const elementColor = getObjectStateColor(element, colorBy).rgbComponents();
    const elementClassName = element.clientID === activatedElementId ?
        'cvat-objects-sidebar-state-item-elements cvat-objects-sidebar-state-active-element' :
        'cvat-objects-sidebar-state-item-elements';

    return (
        <div
            id={`cvat-objects-sidebar-state-item-element-${element.clientID}`}
            onMouseEnter={activate}
            onMouseLeave={onMouseLeave}
            key={clientID}
            className={elementClassName}
            style={{ '--state-item-background': `${elementColor}` } as React.CSSProperties}
        >
            <Text
                type='secondary'
                style={{ fontSize: 10 }}
                className='cvat-objects-sidebar-state-item-object-type-text'
            >
                {`${element.label.name} [${element.shapeType.toUpperCase()}]`}
            </Text>
            <ObjectButtonsContainer objectState={element} />
            {!!element.label.attributes.length && (
                <ItemDetailsContainer
                    readonly={element.lock}
                    objectState={element}
                />
            )}
        </div>
    );
}

export default React.memo(ObjectItemElementComponent);
