// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { useEffect, useRef, useState } from 'react';
import { Canvas3d, isIssueCuboid, ViewType } from 'cvat-canvas3d-wrapper';
import type { Issue, QualityConflict } from 'cvat-core-wrapper';
import { clamp } from 'utils/math';
import { shallowEqual } from 'utils/redux';
import { DRAFT_ISSUE_ID } from 'utils/review/issue-visibility';
import type { ConflictReview } from './use-conflict-cuboids';

export const OVERLAY_GAP = 15;
const FALLBACK_INSET_TOP = 24;

interface Placement {
    id: number;
    x: number;
    y: number;
    cuboid: boolean;
    conflict?: QualityConflict;
}

interface ReviewPane {
    view: ViewType;
    canvasRect: DOMRect;
    expanded: boolean;
    placements: Placement[];
}

interface DialogAnchor {
    id: number;
    clientCoordinates: [number, number];
    canvasRect: DOMRect;
}

interface ReviewPlacementOptions {
    canvas: Canvas3d;
    ready: boolean;
    issues: Issue[];
    conflicts: ConflictReview['conflicts'];
    activeIssueId: number | null;
    newPosition: number[] | null;
    draftView: ViewType;
    preview: { drag: { id: number }; position: number[] } | null;
}

interface ReviewPlacements {
    panes: ReviewPane[];
    dialogAnchor: DialogAnchor | null;
    dialogVisible: boolean;
}

function projectReviewPanes(
    canvas: Canvas3d,
    pins: { id: number; position: number[]; cuboid: boolean }[],
    conflicts: ConflictReview['conflicts'],
): ReviewPane[] {
    const views = canvas.html();
    const expandedItem = views.perspective.closest('.cvat-canvas-grid-root')
        ?.querySelector('.cvat-canvas-grid-fullscreen-item');
    const panes: ReviewPane[] = [];
    for (const view of Object.values(ViewType)) {
        // Covered panes still have non-zero bounds when another pane is expanded.
        if (expandedItem && !expandedItem.contains(views[view])) continue;
        const canvasRect = views[view].getBoundingClientRect();
        if (!canvasRect.width || !canvasRect.height) continue;

        const placements: Placement[] = [];
        if (view === ViewType.PERSPECTIVE || expandedItem) {
            for (const { conflict, position } of conflicts.values()) {
                const point = canvas.projectPosition(position, view, 'top');
                if (!point) continue;
                placements.push({
                    id: conflict.id,
                    conflict,
                    cuboid: true,
                    x: Math.round(clamp(point[0], OVERLAY_GAP, canvasRect.width - OVERLAY_GAP)),
                    y: Math.round(clamp(point[1], 2 * OVERLAY_GAP, canvasRect.height)),
                });
            }
        }
        for (const { id, position, cuboid } of pins) {
            const point = canvas.projectPosition(position, view);
            if (!point) continue;
            placements.push({
                id,
                cuboid,
                x: Math.round(point[0] * 100) / 100,
                y: Math.round(point[1] * 100) / 100,
            });
        }
        panes.push({
            view, canvasRect, expanded: !!expandedItem, placements,
        });
    }
    return panes;
}

function samePane(pane: ReviewPane, previous: ReviewPane): boolean {
    const { canvasRect: rect, placements } = pane;
    const { canvasRect: prev } = previous;
    return pane.view === previous.view && pane.expanded === previous.expanded &&
        rect.left === prev.left && rect.top === prev.top && rect.width === prev.width && rect.height === prev.height &&
        placements.length === previous.placements.length &&
        placements.every((placement, index) => shallowEqual(placement, previous.placements[index]));
}

function getDialogAnchor(
    canvas: Canvas3d, panes: ReviewPane[], id: number | null, preferredView: ViewType,
): DialogAnchor | null {
    if (id === null) return null;
    const pane = panes.find(({ view, expanded }) => expanded || view === preferredView);
    if (!pane) return null;

    const {
        canvasRect, view, expanded, placements,
    } = pane;
    const pin = placements.find((placement) => !placement.conflict && placement.id === id);
    if (!pin && id === DRAFT_ISSUE_ID) return null;

    // Park saved discussions below the pane controls when their marker is off-screen.
    const left = canvasRect.left + (pin?.x ?? 0) + OVERLAY_GAP;
    const top = canvasRect.top + (pin?.y ?? FALLBACK_INSET_TOP) + OVERLAY_GAP;
    // The creation form can be larger than a docked orthographic pane.
    const grid = id === DRAFT_ISSUE_ID && !expanded && view !== ViewType.PERSPECTIVE ?
        canvas.html()[view].closest('.cvat-canvas-grid-root') : null;
    return { id, clientCoordinates: [left, top], canvasRect: grid?.getBoundingClientRect() ?? canvasRect };
}

export default function useReviewPlacements({
    canvas, ready, issues, conflicts, activeIssueId, newPosition, draftView, preview,
}: ReviewPlacementOptions): ReviewPlacements {
    const [panes, setPanes] = useState<ReviewPane[]>([]);
    const lastAnchor = useRef<DialogAnchor | null>(null);

    useEffect(() => {
        if (!ready || (!issues.length && !newPosition && !conflicts.size)) {
            setPanes([]);
            return undefined;
        }
        const regions = newPosition ? [...issues, { id: DRAFT_ISSUE_ID, position: newPosition }] : issues;
        const pins = regions.map(({ id, position }) => ({
            id,
            position: preview?.drag.id === id ? preview.position : position,
            cuboid: isIssueCuboid(position),
        }));
        let animationFrame: number;
        let previous: ReviewPane[] | null = null;
        const updatePositions = (): void => {
            const next = projectReviewPanes(canvas, pins, conflicts);
            if (!previous || next.length !== previous.length || next.some((pane, i) => !samePane(pane, previous[i]))) {
                previous = next;
                setPanes(next);
            }
            animationFrame = requestAnimationFrame(updatePositions);
        };
        updatePositions();
        return () => cancelAnimationFrame(animationFrame);
    }, [canvas, ready, issues, newPosition, preview, conflicts]);

    const dialogId = newPosition ? DRAFT_ISSUE_ID : activeIssueId;
    const anchor = getDialogAnchor(canvas, panes, dialogId, newPosition ? draftView : ViewType.PERSPECTIVE);
    useEffect(() => {
        if (anchor) lastAnchor.current = anchor;
    }, [anchor]);

    // Keep an off-screen draft mounted so camera movement does not discard its text.
    const previous = lastAnchor.current;
    return {
        panes,
        dialogAnchor: anchor ?? (previous?.id === dialogId ? previous : null),
        dialogVisible: !!anchor,
    };
}
