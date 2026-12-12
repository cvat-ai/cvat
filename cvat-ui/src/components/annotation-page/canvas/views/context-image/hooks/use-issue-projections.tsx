// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useMemo } from 'react';
import { useSelector } from 'react-redux';

import { Canvas3d, isIssueCuboid, projectPoint } from 'cvat-canvas3d-wrapper';
import { CombinedState } from 'reducers';
import { getRelatedImageMetadata } from 'utils/related-image-calibrations';
import { shallowEqual } from 'utils/redux';
import { showIssueGeometry, visibleFrameIssues } from 'utils/review/issue-visibility';
import type { ContextImageOverlayProps } from '../context-image';
import { SVGObjectType } from '../context-image-svg-overlay';
import type { SVGObject } from '../context-image-svg-overlay';
import CuboidProjection from '../cuboid-projection';

export default function useIssueProjections({
    contextImageName, imageSize, focusEnabled, onObjectFocused,
}: Pick<ContextImageOverlayProps, 'contextImageName' | 'imageSize'> & {
    focusEnabled: boolean;
    onObjectFocused?(): void;
}): SVGObject[] {
    const {
        canvas, ready, frameIssues, issuesHidden, issuesResolvedHidden, activeIssueId, highlightedIssueId,
        draft, calibration,
    } = useSelector((state: CombinedState) => ({
        canvas: state.annotation.canvas.instance,
        ready: state.annotation.canvas.ready,
        frameIssues: state.review.frameIssues,
        issuesHidden: state.review.issuesHidden,
        issuesResolvedHidden: state.review.issuesResolvedHidden,
        activeIssueId: state.review.activeIssueId,
        highlightedIssueId: state.review.highlightedIssueId,
        draft: state.review.newIssue.position,
        calibration: getRelatedImageMetadata(
            state.annotation.player.frame.data?.calibratedRelatedImagesMetadata || [], contextImageName,
        ),
    }), shallowEqual);

    const { width, height } = imageSize;

    return useMemo<SVGObject[]>(() => {
        if (!ready || !calibration) return [];

        const issues = visibleFrameIssues(frameIssues, issuesHidden, issuesResolvedHidden).filter((issue) => (
            showIssueGeometry(issue, activeIssueId, highlightedIssueId)
        ));
        const regions = draft ? [...issues, { id: 0, position: draft }] : issues;
        return regions.flatMap<SVGObject>(({ id, position }) => {
            if (!position) return [];
            const object = {
                id: `issue-projection:${id}`,
                type: SVGObjectType.ISSUE_PROJECTION,
                className: 'cvat-context-image-issue-projection',
            };
            const highlighted = id === activeIssueId || id === highlightedIssueId;
            if (isIssueCuboid(position)) {
                const color = highlighted ? 'yellow' : 'red';
                return [{
                    ...object,
                    onDoubleClick: focusEnabled && id !== 0 && canvas instanceof Canvas3d ? () => {
                        canvas.focusPosition(position);
                        onObjectFocused?.();
                    } : undefined,
                    render: (scale) => (
                        <g className='cvat-context-image-issue-cuboid' data-issue-id={id}>
                            <CuboidProjection
                                calibration={calibration}
                                cuboidPoints={position}
                                color={color}
                                opacity={0.2}
                                outlined={false}
                                outlineColor={color}
                                occluded={false}
                                scale={scale}
                                imageSize={{ width, height }}
                            />
                        </g>
                    ),
                }];
            }

            const pixel = projectPoint(calibration, position);
            if (!pixel || pixel[0] < 0 || pixel[0] >= width || pixel[1] < 0 || pixel[1] >= height) return [];
            return [{
                ...object,
                render: (scale) => (
                    <circle
                        className='cvat-context-image-issue-point'
                        data-issue-id={id}
                        cx={pixel[0]}
                        cy={pixel[1]}
                        r={4 / scale}
                        fill={highlighted ? '#40a9ff' : '#d9b300'}
                        stroke='rgba(0, 0, 0, 0.7)'
                        strokeWidth={1 / scale}
                    />
                ),
            }];
        });
    }, [
        canvas, ready, calibration, frameIssues, issuesHidden, issuesResolvedHidden,
        activeIssueId, highlightedIssueId, draft, width, height, focusEnabled, onObjectFocused,
    ]);
}
