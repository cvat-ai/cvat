// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { useEffect, useMemo } from 'react';
import { useDispatch, useSelector } from 'react-redux';

import { Canvas3d, isIssueCuboid } from 'cvat-canvas3d-wrapper';
import { ConflictSeverity, ObjectState, QualityConflict } from 'cvat-core-wrapper';
import { highlightConflict } from 'actions/annotation-actions';
import { reviewActions } from 'actions/review-actions';
import { ActiveControl, CombinedState, Workspace } from 'reducers';
import { shallowEqual } from 'utils/redux';
import { isReviewableCuboid } from 'utils/review/reviewable-cuboid';
import useConflictAnnotations from './use-conflict-annotations';

const CONFLICT_COLORS: Record<ConflictSeverity, string> = {
    [ConflictSeverity.ERROR]: '#ff4800',
    [ConflictSeverity.WARNING]: '#ff7301',
};

interface ConflictCuboids {
    conflict: QualityConflict;
    clientIDs: number[];
    position: number[];
    select(): void;
}

export interface ConflictReview {
    conflicts: ReadonlyMap<number, ConflictCuboids>;
    highlightedConflict: QualityConflict | null;
    selectedConflict: QualityConflict | null;
    showRequirements: boolean;
}

export default function useConflictCuboids(canvas: Canvas3d | null, revealMainView: () => void): ConflictReview {
    const dispatch = useDispatch();
    const {
        enabled, highlightedConflict, activeConflictId, showRequirements,
    } = useSelector((state: CombinedState) => ({
        enabled: state.annotation.workspace === Workspace.REVIEW && state.settings.shapes.showGroundTruth &&
            state.annotation.canvas.ready && state.annotation.canvas.activeControl === ActiveControl.CURSOR &&
            !state.review.newIssue.position,
        highlightedConflict: state.annotation.annotations.highlightedConflict,
        activeConflictId: state.review.activeConflictId,
        showRequirements: state.settings.workspace.showConflictRequirements,
    }), shallowEqual);

    const conflictAnnotations = useConflictAnnotations(enabled);
    const conflicts = useMemo(() => {
        const result = new Map<number, ConflictCuboids>();
        if (!canvas) return result;

        for (const { conflict, annotations } of conflictAnnotations) {
            const objects = annotations.filter((state): state is ObjectState => (
                !!state && isReviewableCuboid(state) && isIssueCuboid(state.points)
            ));
            if (!objects.length) continue;
            objects.sort((a, b) => Number(a.isGroundTruth) - Number(b.isGroundTruth));
            const clientIDs = objects.map((object) => object.clientID);
            result.set(conflict.id, {
                conflict,
                clientIDs,
                position: objects[0].points,
                select: () => {
                    dispatch(reviewActions.selectConflict(conflict.id));
                    revealMainView();
                    canvas.focusCuboids(clientIDs);
                },
            });
        }
        return result;
    }, [canvas, conflictAnnotations, dispatch, revealMainView]);

    const selected = activeConflictId === null ? undefined : conflicts.get(activeConflictId);
    const current = (highlightedConflict && conflicts.get(highlightedConflict.id)) ?? selected;

    useEffect(() => {
        const color = current ? CONFLICT_COLORS[current.conflict.severity] : null;
        canvas?.highlight(current?.clientIDs ?? [], color);
    }, [canvas, current]);
    useEffect(() => () => canvas?.highlight([], null), [canvas]);

    useEffect(() => {
        if (activeConflictId !== null && !selected) dispatch(reviewActions.selectConflict(null));
        if (highlightedConflict && !conflicts.has(highlightedConflict.id)) dispatch(highlightConflict(null));
    }, [activeConflictId, selected, highlightedConflict, conflicts, dispatch]);

    useEffect(() => {
        if (!selected) return undefined;
        const clear = (): void => {
            dispatch(reviewActions.selectConflict(null));
            dispatch(highlightConflict(null));
        };
        const onKeyDown = (event: KeyboardEvent): void => {
            if (event.key === 'Escape') clear();
        };
        window.addEventListener('keydown', onKeyDown, true);
        return () => window.removeEventListener('keydown', onKeyDown, true);
    }, [selected, dispatch]);

    return {
        conflicts, highlightedConflict, selectedConflict: selected?.conflict ?? null, showRequirements,
    };
}
