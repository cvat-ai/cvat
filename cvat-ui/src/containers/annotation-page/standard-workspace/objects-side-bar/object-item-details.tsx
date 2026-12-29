// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import { ObjectState, ShapeType } from 'cvat-core-wrapper';
import { CombinedState, Workspace } from 'reducers';
import ObjectItemDetails, { SizeType } from 'components/annotation-page/standard-workspace/objects-side-bar/object-item-details';
import { updateAnnotationsAsync, collapseObjectItems } from 'actions/annotation-actions';
import { connect } from 'react-redux';
import { ThunkDispatch } from 'utils/redux';

interface OwnProps {
    readonly: boolean;
    objectState: ObjectState;
}

interface StateToProps {
    collapsed: boolean;
    workspace: Workspace;
    textContent: string;
    switchDimLockShortcut: string;
}

interface DispatchToProps {
    updateState(objectState: any): void;
    collapseOrExpand(objectState: any, collapsed: boolean): void;
}

function mapStateToProps(state: CombinedState, own: OwnProps): StateToProps {
    const { clientID } = own.objectState;

    const {
        annotation: {
            annotations: {
                collapsedAll,
                collapsed: statesCollapsed,
            },
            workspace,
        },
        settings: {
            workspace: {
                textContent,
            },
        },
        shortcuts: { normalizedKeyMap },
    } = state;

    const collapsed = typeof statesCollapsed[clientID as number] === 'undefined' ? collapsedAll : statesCollapsed[clientID];

    return {
        collapsed,
        workspace,
        textContent,
        switchDimLockShortcut: normalizedKeyMap.SWITCH_DIMENSIONS_LOCK,
    };
}

function mapDispatchToProps(dispatch: ThunkDispatch): DispatchToProps {
    return {
        updateState(objectState: ObjectState): void {
            dispatch(updateAnnotationsAsync([objectState]));
        },
        collapseOrExpand(objectState: ObjectState, collapsed: boolean): void {
            dispatch(collapseObjectItems([objectState], collapsed));
        },
    };
}

type Props = StateToProps & DispatchToProps & OwnProps;

class ObjectItemDetailsContainer extends React.PureComponent<Props> {
    private changeAttribute = (id: number, value: string): void => {
        const { objectState, readonly, updateState } = this.props;
        if (!readonly) {
            const attr: Record<number, string> = {};
            attr[id] = value;
            objectState.attributes = attr;
            updateState(objectState);
        }
    };

    private changeSize = (type: SizeType, value: number): void => {
        const { objectState, readonly, updateState } = this.props;
        if (!readonly && !objectState.dimLocked) {
            if (objectState.shapeType === ShapeType.CUBOID && objectState.points) {
                const points = objectState.points.slice();
                switch (type) {
                    case SizeType.LENGTH:
                        points[6] = value;
                        break;
                    case SizeType.WIDTH:
                        points[7] = value;
                        break;
                    case SizeType.HEIGHT:
                        points[8] = value;
                        break;
                    default:
                        break;
                }
                objectState.points = points;
            }
            updateState(objectState);
        }
    };

    private switchDimLock = (): void => {
        const { objectState, readonly, updateState } = this.props;
        if (readonly) return;
        objectState.dimLocked = !objectState.dimLocked;
        updateState(objectState);
    };

    private collapse = (): void => {
        const { objectState, collapseOrExpand, collapsed } = this.props;
        collapseOrExpand(objectState, !collapsed);
    };

    public render(): JSX.Element {
        const {
            readonly, collapsed, objectState, workspace, textContent, switchDimLockShortcut,
        } = this.props;

        let sizeParams = null;

        if (
            objectState.shapeType === ShapeType.CUBOID && workspace === Workspace.STANDARD3D && objectState.points
        ) {
            sizeParams = {
                length: parseFloat(objectState.points[6].toFixed(2)), // X
                width: parseFloat(objectState.points[7].toFixed(2)), // Y
                height: parseFloat(objectState.points[8].toFixed(2)), // Z
            };
        }
        return (
            <ObjectItemDetails
                readonly={readonly}
                collapsed={collapsed}
                collapse={this.collapse}
                changeAttribute={this.changeAttribute}
                values={{ ...objectState.attributes }}
                attributes={[...objectState.label.attributes]}
                changeSize={this.changeSize}
                sizeParams={sizeParams}
                dimLocked={objectState.dimLocked}
                switchDimLockShortcut={switchDimLockShortcut}
                switchDimLock={this.switchDimLock}
                source={objectState.source}
                score={objectState.score}
                votes={objectState.votes}
                textContent={textContent}
            />
        );
    }
}

export default connect<StateToProps, DispatchToProps, OwnProps, CombinedState>(
    mapStateToProps,
    mapDispatchToProps,
)(ObjectItemDetailsContainer);
