// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import CVATCore from 'cvat-core/src';
import _cvat from 'cvat-core/src/api';
import config from 'config';

import ObjectState, { SerializedData } from 'cvat-core/src/object-state';
import { AudioIntervalState } from 'cvat-core/src/annotations-objects/audio-interval-state';
import Webhook, { type WebhookEvent } from 'cvat-core/src/webhook';
import MLModel from 'cvat-core/src/ml-model';
import CloudStorage from 'cvat-core/src/cloud-storage';
import {
    Label, Attribute,
} from 'cvat-core/src/labels';
import {
    SerializedAttribute, SerializedLabel, SerializedAPISchema,
    SerializedApiToken, SerializedInterval, SerializedUserDeletionBlockers,
    SerializedAccountPendingDeletion, SerializedServerConfiguration,
} from 'cvat-core/src/server-response-types';
import {
    OrganizationMembersFilter, AnalyticsEventsFilter, ApiTokensFilter, ApiTokenModifiableFields,
    UserGrowthDataModifiableFields,
} from 'cvat-core/src/server-request-types';
import { UpdateStatusData } from 'cvat-core/src/core-types';
import { Job, Task } from 'cvat-core/src/session';
import Project from 'cvat-core/src/project';
import {
    AnnotationConflict, ConflictSeverity, QualityConflict, QualityConflictRequirement,
    QualityReport, QualityRequirement,
    QualityRequirementSaveFields, QualitySettings, QualitySettingsSaveFields, QualitySummary,
    QualityReportScoreComponents, QualityReportRequirementCalculation, QualityReportRequirementSummaryItem,
    QualityReportRequirementCalculationStatus, QualityReportRequirementCalculationReason,
} from 'cvat-core/src/quality';
import ConsensusSettings from 'cvat-core/src/consensus-settings';
import ApiToken from 'cvat-core/src/api-token';
import { FramesMetaData, FrameData } from 'cvat-core/src/frames';
import type { CalibratedRelatedImageMetadata } from 'cvat-core/src/frames';
import { ServerError, RequestError } from 'cvat-core/src/exceptions';
import {
    ShapeType, ObjectType, LabelType, ModelKind, ModelProviders, HistoryActions,
    DimensionType, IssueViewFormat, JobType, Source, MembershipRole,
    JobStage, JobState, RQStatus, StorageLocation, MediaType,
} from 'cvat-core/src/enums';
import { Storage, StorageData } from 'cvat-core/src/storage';
import Issue from 'cvat-core/src/issue';
import Comment from 'cvat-core/src/comment';
import User from 'cvat-core/src/user';
import UserGrowthData from 'cvat-core/src/growth';
import Organization, { Membership, Invitation } from 'cvat-core/src/organization';
import AnnotationGuide from 'cvat-core/src/guide';
import { JobValidationLayout, TaskValidationLayout } from 'cvat-core/src/validation-layout';
import AnnotationFormats, { Dumper, Loader } from 'cvat-core/src/annotation-formats';
import { Event } from 'cvat-core/src/event';
import { APIWrapperEnterOptions } from 'cvat-core/src/plugins';
import { BaseShapesAction } from 'cvat-core/src/annotations-actions/base-shapes-action';
import { BaseCollectionAction } from 'cvat-core/src/annotations-actions/base-collection-action';
import { ActionParameterType, BaseAction } from 'cvat-core/src/annotations-actions/base-action';
import { Request, RequestOperation } from 'cvat-core/src/request';
import { ImageProcessing, BaseImageFilter, SerializedImageFilter } from 'cvat-core/src/opencv/image-processing';
import AboutData from 'cvat-core/src/about';
import { MinimalShape, TrackerResults, InteractorResults } from 'cvat-core/src/lambda-manager';
import { fetchAndAssembleAudio } from 'cvat-core/src/audio';

const cvat: CVATCore = _cvat;

cvat.config.backendAPI = '/api';
cvat.config.origin = window.location.origin;
// Set the TUS chunk size to 2 MB. A small value works better in case of a slow internet connection.
// A larger value may cause a server-side timeout errors in the current implementation.
cvat.config.uploadChunkSize = 2;
cvat.config.opencvPath = config.OPENCV_PATH;
cvat.config.previewPlaceholders = {
    [MediaType.POINT_CLOUD]: '/assets/point_cloud_preview.png',
    [MediaType.AUDIO]: '/assets/audio_preview.png',
};
(globalThis as any).cvat = cvat;

function getCore(): typeof cvat {
    return cvat;
}

type ProjectOrTaskOrJob = Project | Task | Job;

export {
    getCore,
    ObjectState,
    AudioIntervalState,
    Label,
    Job,
    Task,
    Project,
    AnnotationGuide,
    Attribute,
    ShapeType,
    HistoryActions,
    Source,
    ObjectType,
    LabelType,
    Storage,
    Webhook,
    Issue,
    User,
    UserGrowthData,
    CloudStorage,
    Organization,
    Membership,
    Invitation,
    Comment,
    MLModel,
    ModelKind,
    ModelProviders,
    DimensionType,
    IssueViewFormat,
    MediaType,
    AnnotationFormats,
    Dumper,
    Loader,
    JobType,
    JobStage,
    JobState,
    RQStatus,
    BaseAction,
    BaseShapesAction,
    BaseCollectionAction,
    QualityReport,
    QualityConflict,
    QualitySettings,
    QualityRequirement,
    QualityReportRequirementCalculationStatus,
    QualityReportRequirementCalculationReason,
    ConsensusSettings,
    ApiToken,
    AnnotationConflict,
    ConflictSeverity,
    FramesMetaData,
    ServerError,
    RequestError,
    Event,
    FrameData,
    ActionParameterType,
    Request,
    JobValidationLayout,
    TaskValidationLayout,
    StorageLocation,
    MembershipRole,
    AboutData,
    BaseImageFilter,
    fetchAndAssembleAudio,
};

export type {
    QualityConflictRequirement,
    SerializedData,
    SerializedAttribute,
    SerializedLabel,
    SerializedApiToken,
    SerializedUserDeletionBlockers,
    SerializedAccountPendingDeletion,
    SerializedServerConfiguration,
    StorageData,
    APIWrapperEnterOptions,
    QualitySummary,
    QualityReportScoreComponents,
    QualityReportRequirementCalculation,
    QualityReportRequirementSummaryItem,
    CVATCore,
    SerializedAPISchema,
    ProjectOrTaskOrJob,
    RequestOperation,
    UpdateStatusData,
    OrganizationMembersFilter,
    QualitySettingsSaveFields,
    QualityRequirementSaveFields,
    AnalyticsEventsFilter,
    MinimalShape,
    InteractorResults,
    TrackerResults,
    ApiTokenModifiableFields,
    ApiTokensFilter,
    UserGrowthDataModifiableFields,
    ImageProcessing,
    SerializedImageFilter,
    SerializedInterval,
    WebhookEvent,
    CalibratedRelatedImageMetadata,
};

export type { IssueMetadata, IssueView } from 'cvat-core/src/issue';
