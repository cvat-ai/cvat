// Copyright (C) 2021-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useEffect } from 'react';
import Layout from 'antd/lib/layout';
import Spin from 'antd/lib/spin';
import notification from 'antd/lib/notification';
import Button from 'antd/lib/button';

import './styles.scss';
import { DimensionType, LabelType } from 'cvat-core-wrapper';
import AttributeAnnotationWorkspace from 'components/annotation-page/attribute-annotation-workspace/attribute-annotation-workspace';
import SingleShapeWorkspace from 'components/annotation-page/single-shape-workspace/single-shape-workspace';
import ReviewAnnotationsWorkspace from 'components/annotation-page/review-workspace/review-workspace';
import StandardWorkspaceComponent from 'components/annotation-page/standard-workspace/standard-workspace';
import StandardWorkspace3DComponent from 'components/annotation-page/standard3D-workspace/standard3D-workspace';
import TagAnnotationWorkspace from 'components/annotation-page/tag-annotation-workspace/tag-annotation-workspace';
import FiltersModalComponent from 'components/annotation-page/top-bar/filters-modal';
import { JobNotFoundComponent } from 'components/common/not-found';
import { BreadcrumbWithFallback } from 'components/common/resource-breadcrumb';
import StatisticsModalComponent from 'components/annotation-page/top-bar/statistics-modal';
import AnnotationTopBarContainer from 'containers/annotation-page/top-bar/top-bar';
import PolySimplifyController from 'containers/annotation-page/standard-workspace/poly-simplify-controller';
import AudioAnnotationPage from 'audio/components/annotation-page/audio-annotation-page';
import { AnnotationState, Workspace } from 'reducers';
import EventRecorder from 'utils/event-recorder';
import { readLatestFrame } from 'utils/remember-latest-frame';
import { EventScope } from 'cvat-core/src/enums';
import { filterApplicableForType } from 'utils/filter-applicable-labels';
import JobNavigation from './job-navigation';
import SearchFramesModal from './top-bar/search-modal';

interface Props {
    jobState: AnnotationState['job'] | null;
    annotationsInitialized: boolean;
    frameNumber: number;
    workspace: Workspace;
    getJob(): void;
    saveLogs(): void;
    closeJob(): void;
    changeFrame(frame: number): void;
    removeOneTimeParameters(): void;
}

export default function AnnotationPageComponent(props: Props): JSX.Element {
    const {
        jobState, annotationsInitialized, workspace, frameNumber,
        getJob, closeJob, saveLogs, changeFrame, removeOneTimeParameters,
    } = props;
    const job = jobState ? jobState.instance : null;
    const fetching = jobState?.fetching;

    useEffect(() => {
        saveLogs();
        const root = window.document.getElementById('root');
        if (root) {
            root.style.minHeight = '720px';
        }

        return () => {
            saveLogs();
            closeJob();

            if (root) {
                root.style.minHeight = '';
            }
        };
    }, []);

    useEffect(() => {
        if (job === null && !fetching) {
            getJob();
        }
    }, [job, fetching, getJob]);

    useEffect(() => {
        // Requesting a job from another workspace reloads the page,
        // so the parameters must stay in the URL until the job is loaded
        if (job && !fetching) {
            removeOneTimeParameters();
        }
    }, [job, fetching, removeOneTimeParameters]);

    useEffect(() => {
        if (!job) return undefined;

        const resumeKey = `cvat-notification-continue-job-${job.id}`;
        const noLabelsKey = `cvat-notification-no-labels-${job.id}`;
        const latestFrame = readLatestFrame(job.id);

        if (typeof latestFrame === 'number' &&
            latestFrame !== frameNumber &&
            latestFrame >= job.startFrame &&
            latestFrame <= job.stopFrame
        ) {
            notification.info({
                key: resumeKey,
                message: `You finished working on frame ${latestFrame}`,
                description: (
                    <span>
                        Press
                        <Button
                            className='cvat-notification-continue-job-button'
                            type='link'
                            onClick={() => {
                                changeFrame(latestFrame);
                                notification.destroy(resumeKey);
                            }}
                        >
                            here
                        </Button>
                        if you would like to continue
                    </span>
                ),
                placement: 'topRight',
                className: 'cvat-notification-continue-job',
            });
        }

        EventRecorder.logger = job.logger;

        const applicableLabels = job.dimension === DimensionType.DIMENSION_1D ?
            filterApplicableForType(LabelType.INTERVAL, job.labels) :
            job.labels;
        if (!applicableLabels.length) {
            notification.warning({
                key: noLabelsKey,
                message: 'No labels',
                description: (
                    <span>
                        {`${job.projectId ? 'Project' : 'Task'} ${
                            job.projectId || job.taskId
                        } does not contain any compatible labels. `}
                        <a href={`/${job.projectId ? 'projects' : 'tasks'}/${job.projectId || job.taskId}/`}>
                            Add
                        </a>
                        {' the first one for editing annotation.'}
                    </span>
                ),
                placement: 'topRight',
                className: 'cvat-notification-no-labels',
            });
        }

        return () => {
            notification.destroy(resumeKey);
            notification.destroy(noLabelsKey);
            EventRecorder.logger = null;
        };
    }, [job?.id]);

    useEffect(() => {
        if (job) {
            job.logger.log(EventScope.loadWorkspace, { obj_name: workspace });
        }
    }, [job, workspace]);

    if (typeof job === 'undefined') {
        return <JobNotFoundComponent />;
    }

    const breadcrumb = (
        <BreadcrumbWithFallback
            resource={job}
            currentActions={<JobNavigation job={annotationsInitialized ? job : null} />}
        />
    );

    if (job === null || !annotationsInitialized) {
        return (
            <>
                {breadcrumb}
                <Spin size='large' className='cvat-spinner' />
            </>
        );
    }

    if (workspace === Workspace.AUDIO) {
        return (
            <>
                {breadcrumb}
                <AudioAnnotationPage />
            </>
        );
    }

    return (
        <Layout className='cvat-annotation-page'>
            {breadcrumb}
            <Layout.Header className='cvat-annotation-header'>
                <AnnotationTopBarContainer />
            </Layout.Header>
            <Layout.Content className='cvat-annotation-layout-content'>
                {(workspace === Workspace.STANDARD3D ||
                    (workspace === Workspace.REVIEW && job.dimension === DimensionType.DIMENSION_3D)) &&
                    <StandardWorkspace3DComponent />}
                {workspace === Workspace.STANDARD && <StandardWorkspaceComponent />}
                {workspace === Workspace.SINGLE_SHAPE && <SingleShapeWorkspace />}
                {workspace === Workspace.ATTRIBUTES && <AttributeAnnotationWorkspace />}
                {workspace === Workspace.TAGS && <TagAnnotationWorkspace />}
                {workspace === Workspace.REVIEW && job.dimension === DimensionType.DIMENSION_2D &&
                    <ReviewAnnotationsWorkspace />}
            </Layout.Content>
            {job.dimension === DimensionType.DIMENSION_2D &&
                [Workspace.STANDARD, Workspace.REVIEW].includes(workspace) &&
                <PolySimplifyController key={workspace} />}
            <FiltersModalComponent />
            <StatisticsModalComponent />
            <SearchFramesModal />
        </Layout>
    );
}
