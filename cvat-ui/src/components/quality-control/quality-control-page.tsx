// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import './styles.scss';

import React, {
    useCallback, useEffect, useReducer, useState,
} from 'react';
import { Row, Col } from 'antd/lib/grid';
import Tabs, { TabsProps } from 'antd/lib/tabs';
import notification from 'antd/lib/notification';
import Result from 'antd/lib/result';
import { useDispatch } from 'react-redux';

import {
    Job, JobType, QualityReport, QualitySettings, Task,
    TaskValidationLayout, getCore, FramesMetaData,
    Project,
} from 'cvat-core-wrapper';
import CVATLoadingSpinner from 'components/common/loading-spinner';
import { ScopedStateProvider } from 'utils/scoped-state';
import {
    BreadcrumbWithFallback, ResourceBreadcrumbItem, ResourcePageNavigation,
} from 'components/common/resource-breadcrumb';
import GoBackButton from 'components/common/go-back-button';
import { CombinedState, InstanceType } from 'reducers';
import { updateJobAsync } from 'actions/jobs-actions';
import { ActionUnion, createAction } from 'utils/redux';
import { useInstanceId, useInstanceType, usePlugins } from 'utils/hooks';
import { inheritsProjectQualitySettings } from 'utils/quality';
import QualityRequirementsTab from './quality-requirements-tab';
import QualityManagementTab from './task-quality/quality-magement-tab';
import QualitySettingsTab, { UpdateSettingsData } from './quality-settings-tab';

const core = getCore();

type QualityControlTabItem = NonNullable<TabsProps['items']>[0];

interface State {
    instance: Task | Project | null;
    instanceType: InstanceType | null;
    fetching: boolean;
    reportRefreshingStatus: string | null;
    validationLayout: TaskValidationLayout | null;
    gtJobInstance: Job | null;
    gtJobMeta: FramesMetaData | null;
    error: Error | null;
    qualitySettings: {
        settings: QualitySettings | null;
        childrenSettings: QualitySettings[] | null;
        parentSettings: QualitySettings | null;
        fetching: boolean;
    };
}

enum ReducerActionType {
    SET_FETCHING = 'SET_FETCHING',
    SET_INSTANCE = 'SET_INSTANCE',
    SET_INSTANCE_TYPE = 'SET_INSTANCE_TYPE',
    SET_TASK_REPORT = 'SET_TASK_REPORT',
    SET_JOBS_REPORTS = 'SET_JOBS_REPORTS',
    SET_QUALITY_SETTINGS = 'SET_QUALITY_SETTINGS',
    SET_QUALITY_SETTINGS_FETCHING = 'SET_QUALITY_SETTINGS_FETCHING',
    SET_REPORT_REFRESHING_STATUS = 'SET_REPORT_REFRESHING_STATUS',
    SET_GT_JOB = 'SET_GT_JOB',
    SET_GT_JOB_META = 'SET_GT_JOB_META',
    SET_VALIDATION_LAYOUT = 'SET_VALIDATION_LAYOUT',
    SET_ERROR = 'SET_ERROR',
}

export const reducerActions = {
    setFetching: (fetching: boolean) => (
        createAction(ReducerActionType.SET_FETCHING, { fetching })
    ),
    setTaskReport: (qualityReport: QualityReport) => (
        createAction(ReducerActionType.SET_TASK_REPORT, { qualityReport })
    ),
    setJobsReports: (qualityReports: QualityReport[]) => (
        createAction(ReducerActionType.SET_JOBS_REPORTS, { qualityReports })
    ),
    setQualitySettings: (
        qualitySettings: QualitySettings,
        childrenSettings: QualitySettings[] | null = null,
        parentSettings: QualitySettings | null = null,
    ) => (
        createAction(ReducerActionType.SET_QUALITY_SETTINGS, { qualitySettings, childrenSettings, parentSettings })
    ),
    setQualitySettingsFetching: (fetching: boolean) => (
        createAction(ReducerActionType.SET_QUALITY_SETTINGS_FETCHING, { fetching })
    ),
    setReportRefreshingStatus: (status: string | null) => (
        createAction(ReducerActionType.SET_REPORT_REFRESHING_STATUS, { status })
    ),
    setGtJob: (gtJobInstance: Job | null) => (
        createAction(ReducerActionType.SET_GT_JOB, { gtJobInstance })
    ),
    setGtJobMeta: (gtJobMeta: FramesMetaData | null) => (
        createAction(ReducerActionType.SET_GT_JOB_META, { gtJobMeta })
    ),
    setValidationLayout: (validationLayout: TaskValidationLayout | null) => (
        createAction(ReducerActionType.SET_VALIDATION_LAYOUT, { validationLayout })
    ),
    setError: (error: Error) => (
        createAction(ReducerActionType.SET_ERROR, { error })
    ),
    setInstance: (instance: Project | Task | null) => (
        createAction(ReducerActionType.SET_INSTANCE, { instance })
    ),
    setInstanceType: (type: InstanceType) => (
        createAction(ReducerActionType.SET_INSTANCE_TYPE, { type })
    ),
};

const reducer = (state: State, action: ActionUnion<typeof reducerActions>): State => {
    if (action.type === ReducerActionType.SET_FETCHING) {
        return {
            ...state,
            fetching: action.payload.fetching,
        };
    }

    if (action.type === ReducerActionType.SET_QUALITY_SETTINGS) {
        return {
            ...state,
            qualitySettings: {
                ...state.qualitySettings,
                settings: action.payload.qualitySettings,
                childrenSettings: action.payload.childrenSettings,
                parentSettings: action.payload.parentSettings,
            },
        };
    }

    if (action.type === ReducerActionType.SET_QUALITY_SETTINGS_FETCHING) {
        return {
            ...state,
            qualitySettings: {
                ...state.qualitySettings,
                fetching: action.payload.fetching,
            },
        };
    }

    if (action.type === ReducerActionType.SET_REPORT_REFRESHING_STATUS) {
        return {
            ...state,
            reportRefreshingStatus: action.payload.status,
        };
    }

    if (action.type === ReducerActionType.SET_GT_JOB) {
        return {
            ...state,
            gtJobInstance: action.payload.gtJobInstance,
        };
    }

    if (action.type === ReducerActionType.SET_GT_JOB_META) {
        return {
            ...state,
            gtJobMeta: action.payload.gtJobMeta,
        };
    }

    if (action.type === ReducerActionType.SET_VALIDATION_LAYOUT) {
        return {
            ...state,
            validationLayout: action.payload.validationLayout,
        };
    }

    if (action.type === ReducerActionType.SET_ERROR) {
        return {
            ...state,
            error: action.payload.error,
        };
    }

    if (action.type === ReducerActionType.SET_INSTANCE) {
        return {
            ...state,
            instance: action.payload.instance,
        };
    }

    if (action.type === ReducerActionType.SET_INSTANCE_TYPE) {
        return {
            ...state,
            instanceType: action.payload.type,
        };
    }

    return state;
};

const supportedTabs = ['requirements', 'jobs', 'tasks', 'management', 'settings'];

function getQualityTabFromHash(): string {
    const [tab] = window.location.hash.slice(1).split('?');
    return supportedTabs.includes(tab) ? tab : supportedTabs[0];
}

function QualityControlPageContent({ requestedInstanceType, requestedInstanceID }: {
    requestedInstanceType: InstanceType;
    requestedInstanceID: number;
}): JSX.Element {
    const reduxDispatch = useDispatch();
    const [state, dispatch] = useReducer(reducer, {
        instance: null,
        instanceType: null,
        fetching: true,
        reportRefreshingStatus: null,
        gtJobInstance: null,
        gtJobMeta: null,
        validationLayout: null,
        error: null,
        qualitySettings: {
            settings: null,
            childrenSettings: null,
            parentSettings: null,
            fetching: false,
        },
    });

    const [activeTab, setActiveTab] = useState(getQualityTabFromHash);
    const [matrixVisible, setMatrixVisible] = useState(false);

    const { instance } = state;
    const pluginTabs = usePlugins((combinedState: CombinedState) => (
        combinedState.plugins.components.qualityControlPage.tabs.items
    ), state, state);

    const receiveInstance = async (type: InstanceType, id: number): Promise<Task | Project | null> => {
        let receivedInstance: Task | Project | null = null;

        try {
            dispatch(reducerActions.setFetching(true));

            if (type === InstanceType.PROJECT) {
                [receivedInstance] = await core.projects.get({ id });
                dispatch(reducerActions.setGtJob(null));
                dispatch(reducerActions.setGtJobMeta(null));
                dispatch(reducerActions.setValidationLayout(null));
            } else if (type === InstanceType.TASK) {
                [receivedInstance] = await core.tasks.get({ id });
                const gtJob = receivedInstance.jobs.find((job: Job) => job.type === JobType.GROUND_TRUTH) ?? null;
                if (gtJob) {
                    const validationLayout: TaskValidationLayout | null = await receivedInstance.validationLayout();
                    const gtJobMeta = await core.frames.getMeta('job', gtJob.id) as FramesMetaData;
                    dispatch(reducerActions.setGtJob(gtJob));
                    dispatch(reducerActions.setGtJobMeta(gtJobMeta));
                    dispatch(reducerActions.setValidationLayout(validationLayout));
                }
            } else {
                return null;
            }

            dispatch(reducerActions.setInstance(receivedInstance));
            dispatch(reducerActions.setInstanceType(type));
        } catch (error: unknown) {
            notification.error({
                message: `Could not receive requested ${type}`,
                description: `${error instanceof Error ? error.message : ''}`,
            });
            throw error;
        }

        return receivedInstance;
    };

    const receiveSettings = async (
        type: InstanceType,
        id: number,
        targetInstance: Task | Project | null,
    ): Promise<void> => {
        try {
            dispatch(reducerActions.setQualitySettingsFetching(true));
            let settings: QualitySettings | null = null;
            let childrenSettings: QualitySettings[] | null = null;
            let parentSettings: QualitySettings | null = null;
            if (type === InstanceType.PROJECT) {
                [settings] = await core.analytics.quality.settings.get({ projectID: id, parentType: 'project' });
                childrenSettings = await core.analytics.quality.settings.get({ projectID: id, parentType: 'task' }, true);
            } else if (type === InstanceType.TASK) {
                [settings] = await core.analytics.quality.settings.get({ taskID: id });

                // Inherited task settings remain stored, but project settings apply to its quality views.
                if (inheritsProjectQualitySettings(targetInstance, settings)) {
                    [parentSettings] = await core.analytics.quality.settings.get(
                        { projectID: targetInstance.projectId, parentType: 'project' },
                    );
                }
            } else {
                return;
            }

            dispatch(reducerActions.setQualitySettings(settings, childrenSettings, parentSettings));
        } catch (error: unknown) {
            notification.error({
                message: 'Could not receive quality settings',
                description: `${error instanceof Error ? error.message : ''}`,
            });
            throw error;
        } finally {
            dispatch(reducerActions.setQualitySettingsFetching(false));
        }
    };

    const initializeData = async (): Promise<void> => {
        try {
            const receivedInstance = await receiveInstance(requestedInstanceType, requestedInstanceID);
            await receiveSettings(requestedInstanceType, requestedInstanceID, receivedInstance);
            setActiveTab(getQualityTabFromHash());
        } catch (error: unknown) {
            dispatch(reducerActions.setError(error instanceof Error ? error : new Error('Unknown error')));
        } finally {
            dispatch(reducerActions.setFetching(false));
        }
    };

    const onSaveQualitySettings = useCallback(async (updatedSettingsData: UpdateSettingsData) => {
        const { settings, childrenSettings } = state.qualitySettings;

        if (!settings) {
            return;
        }

        try {
            dispatch(reducerActions.setQualitySettingsFetching(true));
            const updatedSettings = await Promise.all(
                Object.entries(updatedSettingsData).map(([, data]) => {
                    const { settings: settingsInstance, fields } = data;
                    return settingsInstance.save(fields);
                }),
            );
            const updatedSettingsMap = updatedSettings.reduce((acc, setting) => {
                acc[setting.id] = setting;
                return acc;
            }, {} as Record<number, QualitySettings>);
            const updatedInstanceSettings = updatedSettingsMap[settings.id] ?? settings;
            const updatedChildrenSettings = childrenSettings?.map((childSetting) => {
                const updatedSetting = updatedSettingsMap[childSetting.id];
                return updatedSetting || childSetting;
            }) ?? null;

            let parentSettings: QualitySettings | null = null;
            if (inheritsProjectQualitySettings(instance, updatedInstanceSettings)) {
                [parentSettings] = await core.analytics.quality.settings.get({
                    projectID: instance.projectId, parentType: 'project',
                });
            }

            dispatch(reducerActions.setQualitySettings(
                updatedInstanceSettings, updatedChildrenSettings, parentSettings,
            ));
            notification.info({ message: 'Settings have been updated' });
        } catch (error: unknown) {
            notification.error({
                message: 'Could not save quality settings',
                description: error instanceof Error ? error.message : 'Unknown error',
            });
            throw error;
        } finally {
            dispatch(reducerActions.setQualitySettingsFetching(false));
        }
    }, [
        state.qualitySettings.settings,
        state.qualitySettings.childrenSettings,
        instance,
    ]);

    const refreshQualitySettings = useCallback(async (): Promise<void> => {
        await receiveSettings(requestedInstanceType, requestedInstanceID, instance);
    }, [requestedInstanceType, requestedInstanceID, instance]);

    const updateMeta = async (): Promise<void> => {
        dispatch(reducerActions.setFetching(true));
        try {
            const [newMeta] = await (state.gtJobInstance as Job).frames.save();
            const validationLayout: TaskValidationLayout | null = await (instance as Task).validationLayout();
            dispatch(reducerActions.setGtJobMeta(newMeta));
            dispatch(reducerActions.setValidationLayout(validationLayout));
        } finally {
            dispatch(reducerActions.setFetching(false));
        }
    };

    const onDeleteFrames = useCallback((frameIDs: number[]): void => {
        if (state.gtJobInstance && instance) {
            for (const frameID of frameIDs) {
                state.gtJobInstance.frames.delete(frameID);
            }

            updateMeta();
        }
    }, [state.gtJobInstance]);

    const onRestoreFrames = useCallback((frameIDs: number[]): void => {
        if (state.gtJobInstance && instance) {
            for (const frameID of frameIDs) {
                state.gtJobInstance.frames.restore(frameID);
            }

            updateMeta();
        }
    }, [state.gtJobInstance]);

    const onJobUpdate = useCallback((job: Job, fields: Parameters<Job['save']>[0]): void => {
        reduxDispatch(updateJobAsync(job, fields))
            .then(() => receiveInstance(requestedInstanceType, requestedInstanceID).catch(() => undefined))
            .catch((error: unknown) => {
                notification.error({
                    message: 'Could not update job',
                    description: error instanceof Error ? error.message : '',
                });
            }).finally(() => {
                dispatch(reducerActions.setFetching(false));
            });
    }, [reduxDispatch, requestedInstanceType, requestedInstanceID]);

    useEffect(() => {
        initializeData();
    }, [requestedInstanceType, requestedInstanceID]);

    useEffect(() => {
        const onHashChange = (): void => setActiveTab(getQualityTabFromHash());
        window.addEventListener('hashchange', onHashChange);
        return () => window.removeEventListener('hashchange', onHashChange);
    }, []);

    useEffect(() => {
        const [tab, query] = window.location.hash.slice(1).split('?');
        const hash = activeTab === tab && query ? `${activeTab}?${query}` : activeTab;
        window.history.replaceState(null, '', `#${hash}`);
    }, [activeTab]);

    const onTabKeyChange = useCallback((key: string): void => {
        setActiveTab(key);
    }, []);

    const section = 'Quality control';
    const [hashTab, hashQuery] = window.location.hash.slice(1).split('?');
    const showMatrix = matrixVisible && hashTab === activeTab && Boolean(hashQuery);
    const sectionParents: ResourceBreadcrumbItem[] = [];
    if (showMatrix) {
        sectionParents.push({ title: section, href: `#${activeTab}` });
        const params = new URLSearchParams(hashQuery);
        const jobId = params.get('job');
        const taskId = params.get('task');
        if (activeTab === 'jobs' && jobId) sectionParents.push({ title: `Job #${jobId}` });
        if (activeTab === 'tasks' && taskId) sectionParents.push({ title: `Task #${taskId}` });
    }
    let tabs: JSX.Element | null = null;

    const {
        fetching,
        gtJobInstance,
        gtJobMeta,
        validationLayout,
        error,
        qualitySettings: {
            settings: qualitySettings,
            fetching: qualitySettingsFetching,
            childrenSettings: childrenQualitySettings,
        },
    } = state;

    if (error) {
        return (
            <div className='cvat-quality-control-page'>
                <div className='cvat-quality-control-page-error'>
                    <Result
                        status='error'
                        title='Could not open the page'
                        subTitle={error.message}
                        extra={<GoBackButton />}
                    />
                </div>
            </div>
        );
    }

    if (fetching || qualitySettingsFetching) {
        return (
            <div className='cvat-quality-control-page'>
                <div className='cvat-quality-control-loading'>
                    <BreadcrumbWithFallback resource={instance} section={section} />
                    <CVATLoadingSpinner />
                </div>
            </div>
        );
    }

    if (instance) {
        const tabsItems: QualityControlTabItem[] = [];
        const isTaskWithGT = instance instanceof Task && !!gtJobInstance && !!gtJobMeta;
        const isProject = instance instanceof Project;

        const sortedPluginTabs = [...pluginTabs].sort((first, second) => first.weight - second.weight);
        for (const [index, { component }] of sortedPluginTabs.entries()) {
            const renderPluginTab = component as (
                props: {
                    key: number;
                    targetProps: State & { onMatrixVisibilityChange(visible: boolean): void };
                }
            ) => QualityControlTabItem | null;
            const tabItem = renderPluginTab({
                key: index,
                targetProps: { ...state, onMatrixVisibilityChange: setMatrixVisible },
            });

            if (tabItem) {
                tabsItems.push(tabItem);
            }
        }

        if (!pluginTabs.length && qualitySettings) {
            tabsItems.push({
                key: 'requirements',
                label: 'Requirements',
                children: (
                    <QualityRequirementsTab
                        instance={instance}
                        qualitySettings={{ settings: qualitySettings, childrenSettings: childrenQualitySettings }}
                    />
                ),
            });
        }

        if (isTaskWithGT && validationLayout && qualitySettings) {
            tabsItems.push({
                key: 'management',
                label: 'Management',
                children: (
                    <QualityManagementTab
                        task={instance}
                        gtJobInstance={gtJobInstance}
                        gtJobId={gtJobInstance.id}
                        gtJobMeta={gtJobMeta}
                        validationLayout={validationLayout}
                        qualitySettings={qualitySettings}
                        onJobUpdate={onJobUpdate}
                        onDeleteFrames={onDeleteFrames}
                        onRestoreFrames={onRestoreFrames}
                    />
                ),
            });
        }

        if ((isTaskWithGT || isProject) && qualitySettings) {
            tabsItems.push({
                key: 'settings',
                label: 'Settings',
                children: (
                    <QualitySettingsTab
                        instance={instance}
                        fetching={qualitySettingsFetching}
                        qualitySettings={state.qualitySettings}
                        labels={instance.labels}
                        setQualitySettings={onSaveQualitySettings}
                        refreshQualitySettings={refreshQualitySettings}
                    />
                ),
            });
        }

        const resolvedActiveTab = tabsItems.some((item) => item.key === activeTab) ?
            activeTab : tabsItems[0]?.key?.toString();

        tabs = (
            <Tabs
                type='card'
                activeKey={resolvedActiveTab}
                defaultActiveKey='requirements'
                onChange={onTabKeyChange}
                className='cvat-quality-control-page-tabs'
                items={tabsItems}
            />
        );
    }

    return (
        <Row className='cvat-quality-control-page'>
            <Col className='cvat-quality-control-wrapper' span={24}>
                <Row justify='center' className='cvat-quality-control-inner-wrapper'>
                    <Col span={22} xl={18} xxl={14} className='cvat-quality-control-inner'>
                        <ResourcePageNavigation
                            resource={instance}
                            section={showMatrix ? 'Confusion matrix' : section}
                            sectionParents={sectionParents}
                        />
                        {tabs}
                    </Col>
                </Row>
            </Col>
        </Row>
    );
}

function QualityControlPage(): JSX.Element {
    const requestedInstanceType: InstanceType = useInstanceType();
    const requestedInstanceID = useInstanceId(requestedInstanceType);

    return (
        <ScopedStateProvider scope={`${requestedInstanceType}:${requestedInstanceID}`}>
            <QualityControlPageContent
                requestedInstanceType={requestedInstanceType}
                requestedInstanceID={requestedInstanceID}
            />
        </ScopedStateProvider>
    );
}

export default React.memo(QualityControlPage);
