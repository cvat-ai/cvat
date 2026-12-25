// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { useEffect, useMemo, useRef } from 'react';
import { useDispatch, useSelector } from 'react-redux';

import { Canvas3d, isIssueCuboid } from 'cvat-canvas3d-wrapper';
import { ConflictSeverity, ObjectState, QualityConflict } from 'cvat-core-wrapper';
import { highlightConflict } from 'actions/annotation-actions';
import { reviewActions } from 'actions/review-actions';
import { ActiveControl, CombinedState, Workspace } from 'reducers';
import { shallowEqual } from 'utils/redux';
import { isReviewableCuboid } from 'utils/review/reviewable-cuboid';
import useConflictAnnotations from './use-conflict-annotations';

interface ConflictCuboids {
    conflict: QualityConflict;
    clientIDs: number[];
    position: number[];
}

interface ConflictReview {
    conflicts: ConflictCuboids[];
    highlightedConflict: QualityConflict | null;
    selectedConflict: QualityConflict | null;
    showRequirements: boolean;
}

export default function useConflictCuboids(canvas: Canvas3d, revealMainView: () => void): ConflictReview {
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
        return conflictAnnotations.flatMap<ConflictCuboids>(({ conflict, annotations }) => {
            const objects = annotations.filter((state): state is ObjectState => (
                !!state && isReviewableCuboid(state) && isIssueCuboid(state.points)
            ));
            if (!objects.length) return [];
            objects.sort((a, b) => Number(a.isGroundTruth) - Number(b.isGroundTruth));
            return [{
                conflict,
                clientIDs: objects.map((object) => object.clientID),
                position: objects[0].points,
            }];
        });
    }, [conflictAnnotations]);

    const selected = conflicts.find(({ conflict }) => conflict.id === activeConflictId);
    const current = conflicts.find(({ conflict }) => conflict.id === highlightedConflict?.id) ?? selected;
    const focusedId = useRef<number | null>(null);

    useEffect(() => {
        const color = current?.conflict.severity === ConflictSeverity.WARNING ? '#ff7301' : '#ff4800';
        canvas.highlight(current?.clientIDs ?? [], color);
    }, [canvas, current]);
    useEffect(() => () => canvas.highlight([], null), [canvas]);

    useEffect(() => {
        if (activeConflictId === null) focusedId.current = null;
        if (!selected || focusedId.current === selected.conflict.id) return;
        focusedId.current = selected.conflict.id;
        revealMainView();
        canvas.focusCuboids(selected.clientIDs);
    }, [activeConflictId, selected, canvas, revealMainView]);

    useEffect(() => {
        if (!enabled && highlightedConflict) dispatch(highlightConflict(null));
    }, [enabled, highlightedConflict, dispatch]);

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
