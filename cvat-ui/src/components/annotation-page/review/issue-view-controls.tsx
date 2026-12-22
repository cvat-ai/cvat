// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import { useDispatch, useSelector } from 'react-redux';
import Button from 'antd/lib/button';
import { saveIssueViewAsync } from 'actions/review-actions';
import { Canvas3d } from 'cvat-canvas3d-wrapper';
import { Issue, IssueViewFormat } from 'cvat-core-wrapper';
import { ActiveControl, CombinedState, Workspace } from 'reducers';
import { shallowEqual } from 'utils/redux';

export default function IssueViewControls({ issue, isFetching }: {
    issue: Issue;
    isFetching: boolean;
}): JSX.Element | null {
    const dispatch = useDispatch();
    const {
        canvas, ready, activeControl, navigationBlocked, workspace,
    } = useSelector((state: CombinedState) => ({
        canvas: state.annotation.canvas.instance,
        ready: state.annotation.canvas.ready,
        activeControl: state.annotation.canvas.activeControl,
        navigationBlocked: state.annotation.player.navigationBlocked,
        workspace: state.annotation.workspace,
    }), shallowEqual);
    const { id } = issue;
    if (!(canvas instanceof Canvas3d) || typeof id !== 'number') return null;

    const savedView = issue.metadata?.views?.perspective;
    const canSave = workspace === Workspace.REVIEW;
    const canRestore = savedView?.format === IssueViewFormat.PERSPECTIVE_3D_V1;
    if (!canSave && !canRestore) return null;

    const disabled = isFetching || !ready || activeControl !== ActiveControl.CURSOR || navigationBlocked;

    return (
        <div className='cvat-issue-view-controls'>
            {canSave && (
                <Button
                    className='cvat-issue-save-view'
                    type='link'
                    size='small'
                    disabled={disabled}
                    onClick={(event) => {
                        event.stopPropagation();
                        const view = canvas.getView();
                        if (view) {
                            dispatch(saveIssueViewAsync(id, { ...view, format: IssueViewFormat.PERSPECTIVE_3D_V1 }));
                        }
                    }}
                >
                    Save current view
                </Button>
            )}
            {canRestore && (
                <Button
                    className='cvat-issue-restore-view'
                    type='link'
                    size='small'
                    disabled={disabled}
                    onClick={(event) => {
                        event.stopPropagation();
                        canvas.restoreView(savedView);
                    }}
                >
                    Restore review view
                </Button>
            )}
        </div>
    );
}
