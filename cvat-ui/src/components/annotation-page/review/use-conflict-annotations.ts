// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { useMemo } from 'react';
import { useSelector } from 'react-redux';

import type { ObjectState, QualityConflict } from 'cvat-core-wrapper';
import type { CombinedState } from 'reducers';
import getHiddenZLayers from 'utils/get-hidden-z-layers';
import { findConflictAnnotation } from 'utils/quality';
import { shallowEqual } from 'utils/redux';

interface ConflictAnnotations {
    conflict: QualityConflict;
    // Keep the report order so a missing primary annotation never shifts the 2D anchor to Ground Truth.
    annotations: (ObjectState | undefined)[];
}

export default function useConflictAnnotations(enabled: boolean): ConflictAnnotations[] {
    const {
        frameConflicts, states, hiddenLayers, job, gtJob,
    } = useSelector((state: CombinedState) => ({
        frameConflicts: state.review.frameConflicts,
        states: state.annotation.annotations.states,
        hiddenLayers: getHiddenZLayers(state),
        job: state.annotation.job.instance,
        gtJob: state.annotation.job.groundTruthInfo.groundTruthInstance,
    }), shallowEqual);

    return useMemo(() => {
        if (!enabled || !gtJob || !frameConflicts.length) return [];

        const sources = new Map<number, ObjectState[]>([
            [job.id, states.filter((state: ObjectState) => !state.isGroundTruth)],
            [gtJob.id, states.filter((state: ObjectState) => state.isGroundTruth)],
        ]);
        return frameConflicts.map((conflict) => ({
            conflict,
            annotations: conflict.annotationConflicts.map((reference) => {
                const source = sources.get(reference.jobID);
                if (!source) return undefined;
                const annotation = findConflictAnnotation(source, reference);
                if (!annotation || annotation.hidden || hiddenLayers.has(annotation.zOrder)) return undefined;
                return annotation;
            }),
        }));
    }, [enabled, frameConflicts, states, hiddenLayers, job, gtJob]);
}
