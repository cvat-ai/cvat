// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useCallback, useId, useMemo } from 'react';
import { useSelector } from 'react-redux';

import {
    Canvas3d, ISSUE_PATTERN, isIssueCuboid, projectPoint,
} from 'cvat-canvas3d-wrapper';
import { CombinedState } from 'reducers';
import { getRelatedImageMetadata } from 'utils/related-image-calibrations';
import { shallowEqual } from 'utils/redux';
import {
    DRAFT_ISSUE_ID, isIssueCuboidHighlighted, showIssueGeometry, visibleFrameIssues,
} from 'utils/review/issue-visibility';
import type { ContextImageOverlayProps } from '../context-image';
import { SVGObjectType } from '../context-image-svg-overlay';
import type { SVGObject } from '../context-image-svg-overlay';
import CuboidProjection from '../cuboid-projection';

const CUBOID_PROJECTION_CLASS = 'cvat-context-image-issue-cuboid';

interface IssueProjectionInteraction {
    objects: SVGObject[];
    onDoubleClick(event: React.MouseEvent<SVGSVGElement>): void;
}

export default function useIssueProjections({
    contextImageName, imageSize, focusEnabled, onObjectFocused,
}: Pick<ContextImageOverlayProps, 'contextImageName' | 'imageSize'> & {
    focusEnabled: boolean;
    onObjectFocused?(): void;
}): IssueProjectionInteraction {
    const {
        canvas, ready, frameIssues, issuesHidden, issuesResolvedHidden, activeIssueId, highlightedIssueId,
        draft, calibration, workspace,
    } = useSelector((state: CombinedState) => ({
        canvas: state.annotation.canvas.instance,
        ready: state.annotation.canvas.ready,
        frameIssues: state.review.frameIssues,
        issuesHidden: state.review.issuesHidden,
        issuesResolvedHidden: state.review.issuesResolvedHidden,
        activeIssueId: state.review.activeIssueId,
        highlightedIssueId: state.review.highlightedIssueId,
        draft: state.review.newIssue.position,
        workspace: state.annotation.workspace,
        calibration: getRelatedImageMetadata(
            state.annotation.player.frame.data?.calibratedRelatedImagesMetadata || [], contextImageName,
        ),
    }), shallowEqual);

    const { width, height } = imageSize;
    const patternPrefix = useId();

    const objects = useMemo<SVGObject[]>(() => {
        if (!ready || !calibration) return [];

        const issues = visibleFrameIssues(frameIssues, issuesHidden, issuesResolvedHidden).filter((issue) => (
            showIssueGeometry(issue, activeIssueId, highlightedIssueId)
        ));
        const regions = draft ? [...issues, { id: DRAFT_ISSUE_ID, position: draft }] : issues;
        return regions.flatMap<SVGObject>(({ id, position }) => {
            if (!position) return [];
            const object = {
                id: `issue-projection:${id}`,
                type: SVGObjectType.ISSUE_PROJECTION,
                className: 'cvat-context-image-issue-projection',
                passive: true,
            };
            if (!isIssueCuboid(position)) {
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
                            fill={ISSUE_PATTERN.color}
                        />
                    ),
                }];
            }

            const highlighted = isIssueCuboidHighlighted(id, activeIssueId, highlightedIssueId, workspace);
            const color = highlighted ? ISSUE_PATTERN.highlightColor : ISSUE_PATTERN.color;
            const patternId = `${patternPrefix}-issue-${id}`;
            const { spacing, strokeWidth } = ISSUE_PATTERN;
            return [{
                ...object,
                render: (scale) => (
                    <g className={CUBOID_PROJECTION_CLASS} data-issue-id={id}>
                        <defs>
                            <pattern
                                id={patternId}
                                patternUnits='userSpaceOnUse'
                                patternTransform='rotate(45)'
                                width={spacing / scale}
                                height={spacing / scale}
                            >
                                <rect
                                    width={strokeWidth / scale}
                                    height={spacing / scale}
                                    fill={color}
                                />
                            </pattern>
                        </defs>
                        <CuboidProjection
                            calibration={calibration}
                            cuboidPoints={position}
                            color={color}
                            fill={`url(#${patternId})`}
                            opacity={ISSUE_PATTERN.opacity}
                            outlined={false}
                            outlineColor={color}
                            occluded={false}
                            scale={scale}
                            imageSize={{ width, height }}
                        />
                    </g>
                ),
            }];
        });
    }, [
        ready, calibration, frameIssues, issuesHidden, issuesResolvedHidden,
        activeIssueId, highlightedIssueId, draft, width, height, patternPrefix, workspace,
    ]);

    const onDoubleClick = useCallback((event: React.MouseEvent<SVGSVGElement>): void => {
        if (!focusEnabled || !(canvas instanceof Canvas3d)) return;

        const { currentTarget, clientX, clientY } = event;
        const screenPoint = new DOMPoint(clientX, clientY);
        const selector = `.${CUBOID_PROJECTION_CLASS}[data-issue-id]:not([data-issue-id="${DRAFT_ISSUE_ID}"])`;
        // Check the topmost saved cuboid first. Its projection stays passive for hover and single clicks.
        const projection = Array.from(currentTarget.querySelectorAll<SVGGElement>(selector))
            .reverse().find((group) => Array.from(group.querySelectorAll<SVGGeometryElement>('polygon, line'))
                .some((shape) => {
                    const matrix = shape.getScreenCTM();
                    if (!matrix) return false;
                    const point = screenPoint.matrixTransform(matrix.inverse());
                    return shape.tagName === 'polygon' ? shape.isPointInFill(point) : shape.isPointInStroke(point);
                }));
        if (!projection) return;

        const issueId = Number(projection.dataset.issueId);
        const position = frameIssues.find(({ id }) => id === issueId)?.position;
        if (!position || !isIssueCuboid(position)) return;

        event.stopPropagation();
        canvas.focusPosition(position);
        onObjectFocused?.();
    }, [canvas, focusEnabled, frameIssues, onObjectFocused]);

    return { objects, onDoubleClick };
}
