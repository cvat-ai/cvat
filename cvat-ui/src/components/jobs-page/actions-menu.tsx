// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useCallback } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { shallowEqual } from 'utils/redux';
import Dropdown from 'antd/lib/dropdown';
import Modal from 'antd/lib/modal';

import {
    Job, JobStage, JobState, JobType, User,
} from 'cvat-core-wrapper';
import { useDropdownEditField, usePlugins, useResourceListUrl } from 'utils/hooks';
import { CombinedState } from 'reducers';
import { exportActions } from 'actions/export-actions';
import { importActions } from 'actions/import-actions';
import { mergeConsensusJobsAsync } from 'actions/consensus-actions';
import { deleteJobAsync, jobsActions, updateJobAsync } from 'actions/jobs-actions';
import { makeBulkOperationAsync } from 'actions/bulk-actions';
import { selectionActions } from 'actions/selection-actions';

import UserSelector from 'components/task-page/user-selector';
import { JobStageSelector, JobStateSelector } from 'components/job-item/job-selectors';
import { makeKey } from 'reducers/consensus-reducer';
import JobActionsItems from './actions-menu-items';

interface Props {
    jobInstance: Job;
    triggerElement: JSX.Element;
    dropdownTrigger?: ('click' | 'hover' | 'contextMenu')[];
    onApplyFilter?: (filter: string | null) => void;
}

function JobActionsComponent(
    props: Readonly<Props>,
): JSX.Element {
    const {
        jobInstance,
        triggerElement,
        dropdownTrigger,
        onApplyFilter,
    } = props;
    const dispatch = useDispatch();
    const getListUrl = useResourceListUrl();

    const pluginActions = usePlugins((state: CombinedState) => state.plugins.components.jobActions.items, props);
    const {
        mergingConsensus,
        selectedIds,
        allJobs,
        currentOrganization,
    } = useSelector((state: CombinedState) => ({
        mergingConsensus: state.consensus.actions.merging,
        selectedIds: state.jobs.selected,
        allJobs: state.jobs.current,
        currentOrganization: state.organizations.current,
    }), shallowEqual);
    const isBulkMode = selectedIds.length > 1;

    let jobsToAct: Job[] = [jobInstance];
    if (selectedIds.includes(jobInstance.id)) {
        jobsToAct = allJobs.filter((m) => selectedIds.includes(m.id));
    }
    const isExportAnnotationsDisabled = isBulkMode &&
        new Set(jobsToAct.map((job) => job.dimension)).size > 1;

    const {
        dropdownOpen,
        editField,
        startEditField,
        stopEditField,
        onOpenChange,
        onMenuClick,
    } = useDropdownEditField();

    const onOpenBugTracker = useCallback(() => {
        if (jobInstance.bugTracker) {
            window.open(jobInstance.bugTracker, '_blank', 'noopener noreferrer');
        }
    }, [jobInstance.bugTracker]);

    const onImportAnnotations = useCallback(() => {
        dispatch(importActions.openImportDatasetModal(jobInstance));
    }, [jobInstance]);

    const onExportAnnotations = useCallback(() => {
        dispatch(exportActions.openExportDatasetModal(jobInstance));
    }, [jobInstance]);

    const onAddReplicas = useCallback(() => {
        dispatch(jobsActions.openAddReplicasModal(jobsToAct));
    }, [jobsToAct]);

    const onDistributeJobs = useCallback(() => {
        dispatch(jobsActions.openDistributeJobsModal(jobsToAct));
    }, [jobsToAct]);

    const onMergeConsensusJob = useCallback(() => {
        Modal.confirm({
            title: 'The replica jobs will be merged',
            content: 'Existing annotations in the parent job will be updated. Continue?',
            className: 'cvat-modal-confirm-consensus-merge-job',
            onOk: () => {
                dispatch(mergeConsensusJobsAsync(jobInstance));
            },
            okButtonProps: {
                type: 'primary',
                danger: true,
            },
            okText: 'Merge',
        });
    }, [jobInstance]);

    const onDeleteJob = useCallback(() => {
        Modal.confirm({
            title: isBulkMode ?
                `Delete ${jobsToAct.length} selected jobs` :
                `The job ${jobInstance.id} will be deleted`,
            content: isBulkMode ?
                'All related data (annotations) for all selected jobs will be lost. Continue?' :
                'All related data (annotations) will be lost. Continue?',
            className: 'cvat-modal-confirm-delete-job',
            onOk: () => {
                setTimeout(() => {
                    dispatch(makeBulkOperationAsync(
                        jobsToAct,
                        async (job) => {
                            if (job.type === JobType.GROUND_TRUTH || job.type === JobType.REPLICA) {
                                await dispatch(deleteJobAsync(job));
                            }
                        },
                        (job, idx, total) => `Deleting job #${job.id} (${idx + 1}/${total})`,
                    ));
                }, 0);
            },
            okButtonProps: {
                type: 'primary',
                danger: true,
            },
            okText: isBulkMode ? 'Delete selected' : 'Delete',
        });
    }, [jobInstance, isBulkMode, jobsToAct, dispatch]);

    const onGoToParent = useCallback(() => {
        if (onApplyFilter) {
            const parentIds = [...new Set(
                jobsToAct.map((j) => j?.parentJobId).filter((id) => id != null),
            )];
            const logic = JSON.stringify({
                or: parentIds.map((id) => ({ '==': [{ var: 'id' }, id] })),
            });
            onApplyFilter(logic);
            dispatch(selectionActions.clearSelectedResources());
        }
    }, [jobsToAct, onApplyFilter, dispatch]);

    const onGoToReplicas = useCallback(() => {
        if (onApplyFilter) {
            const jobIds = selectedIds.length ? selectedIds : [jobInstance.id];
            const logic = JSON.stringify({
                or: jobIds.map((id) => ({ '==': [{ var: 'parent_job_id' }, id] })),
            });
            onApplyFilter(logic);
            dispatch(selectionActions.clearSelectedResources());
        }
    }, [jobInstance.id, onApplyFilter, selectedIds, dispatch]);

    const onUpdateJobField = useCallback((
        fields: Partial<{ assignee: User | null; state: JobState; stage: JobStage; }>,
    ) => {
        const jobsNeedingUpdate = jobsToAct.filter((job) => {
            if (fields.assignee !== undefined) {
                return job.assignee?.id !== fields.assignee?.id;
            }
            if (fields.state !== undefined) {
                return job.state !== fields.state;
            }
            if (fields.stage !== undefined) {
                return job.stage !== fields.stage;
            }
            return true;
        });

        stopEditField();
        if (jobsNeedingUpdate.length === 0) {
            return;
        }

        dispatch(makeBulkOperationAsync(
            jobsNeedingUpdate,
            async (job) => {
                await dispatch(updateJobAsync(job, fields));
            },
            (job, idx, total) => `Updating job #${job.id} (${idx + 1}/${total})`,
        ));
    }, [jobsToAct, dispatch, stopEditField]);

    let menuItems;
    if (editField) {
        const fieldSelectors: Record<string, JSX.Element> = {
            assignee: (
                <UserSelector
                    value={isBulkMode ? null : jobInstance.assignee}
                    onSelect={(value: User | null): void => {
                        onUpdateJobField({ assignee: value });
                    }}
                />
            ),
            state: (
                <JobStateSelector
                    value={isBulkMode ? null : jobInstance.state}
                    onSelect={(value) => onUpdateJobField({ state: value })}
                />
            ),
            stage: (
                <JobStageSelector
                    value={isBulkMode ? null : jobInstance.stage}
                    onSelect={(value) => onUpdateJobField({ stage: value })}
                />
            ),
        };
        menuItems = [{
            key: `${editField}-selector`,
            label: fieldSelectors[editField],
        }];
    } else {
        menuItems = JobActionsItems({
            startEditField,
            jobId: jobInstance.id,
            taskId: jobInstance.taskId,
            projectId: jobInstance.projectId,
            getListUrl,
            pluginActions,
            isMergingConsensusEnabled: mergingConsensus[makeKey(jobInstance)],
            onOpenBugTracker: jobInstance.bugTracker ? onOpenBugTracker : null,
            onImportAnnotations,
            onExportAnnotations,
            onMergeConsensusJob: jobInstance.replicasCount > 0 ? onMergeConsensusJob : null,
            onAddReplicas: jobsToAct.every((job) => job.type === JobType.ANNOTATION) ?
                onAddReplicas : null,
            onDistributeJobs: jobsToAct.length > 1 && currentOrganization ? onDistributeJobs : null,
            onDeleteJob: (
                jobInstance.type === JobType.GROUND_TRUTH || jobInstance.type === JobType.REPLICA
            ) ? onDeleteJob : null,
            onGoToParent: jobInstance.parentJobId ? onGoToParent : null,
            onGoToReplicas: jobInstance.replicasCount > 0 ? onGoToReplicas : null,
            jobsToAct,
            isExportAnnotationsDisabled,
        }, props);
    }

    return (
        <Dropdown
            destroyPopupOnHide
            trigger={dropdownTrigger || ['click']}
            open={dropdownOpen}
            onOpenChange={onOpenChange}
            className='job-actions-menu'
            menu={{
                selectable: false,
                className: 'cvat-job-item-menu',
                items: menuItems,
                onClick: onMenuClick,
            }}
        >
            {triggerElement}
        </Dropdown>
    );
}

export default React.memo(JobActionsComponent);
