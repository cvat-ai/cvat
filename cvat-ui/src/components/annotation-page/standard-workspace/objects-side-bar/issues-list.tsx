// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import { useSelector, useDispatch } from 'react-redux';
import { shallowEqual } from 'utils/redux';
import dayjs from 'dayjs';
import Icon, {
    LeftOutlined, RightOutlined, EyeInvisibleFilled, EyeOutlined,
    CheckCircleFilled, CheckCircleOutlined,
} from '@ant-design/icons';
import { Row, Col } from 'antd/lib/grid';
import Text from 'antd/lib/typography/Text';

import {
    activateObject, fetchAnnotationsAsync, changeFrameAsync, highlightConflict,
} from 'actions/annotation-actions';
import { reviewActions } from 'actions/review-actions';
import CVATTooltip from 'components/common/cvat-tooltip';
import { ActiveControl, CombinedState, Workspace } from 'reducers';
import Paragraph from 'antd/lib/typography/Paragraph';
import {
    ConflictSeverity, QualityConflict, Issue, DimensionType,
} from 'cvat-core-wrapper';
import { changeShowGroundTruth } from 'actions/settings-actions';
import { ShowGroundTruthIcon } from 'icons';
import ConflictRequirements from '../../review/conflict-requirements';

export interface IssuesListProps {
    onFocusIssue?(issue: Issue): void;
    conflictActions?: ReadonlyMap<number, { select(): void }>;
}

export default function IssuesListComponent({ onFocusIssue, conflictActions }: IssuesListProps): JSX.Element {
    const dispatch = useDispatch();
    const {
        job,
        frame,
        frameIssues,
        frameConflicts,
        showGroundTruth,
        issues,
        conflicts,
        issuesHidden,
        issuesResolvedHidden,
        highlightedConflict,
        workspace,
        ready,
        activeControl,
        is3D,
        activeIssueId,
        activeConflictId,
        navigationBlocked,
    } = useSelector((state: CombinedState) => ({
        job: state.annotation.job.instance,
        frame: state.annotation.player.frame.number,
        frameIssues: state.review.frameIssues,
        frameConflicts: state.review.frameConflicts,
        showGroundTruth: state.settings.shapes.showGroundTruth,
        issues: state.review.issues,
        conflicts: state.review.conflicts,
        issuesHidden: state.review.issuesHidden,
        issuesResolvedHidden: state.review.issuesResolvedHidden,
        highlightedConflict: state.annotation.annotations.highlightedConflict,
        workspace: state.annotation.workspace,
        ready: state.annotation.canvas.ready,
        activeControl: state.annotation.canvas.activeControl,
        is3D: state.annotation.job.instance?.dimension === DimensionType.DIMENSION_3D,
        activeIssueId: state.review.activeIssueId,
        activeConflictId: state.review.activeConflictId,
        navigationBlocked: state.annotation.player.navigationBlocked,
    }), shallowEqual);

    if (workspace === Workspace.AUDIO) {
        throw new Error('Not supported in audio workspace');
    }

    const selectIssue = (issue: Issue): void => {
        onFocusIssue?.(issue);
        dispatch(reviewActions.selectIssue(issue.id));
    };

    const frames = issues
        .filter((issue) => !issuesResolvedHidden || !issue.resolved)
        .map((issue) => issue.frame);
    if (showGroundTruth) {
        for (const conflict of conflicts) {
            if (conflict.frame !== null) frames.push(conflict.frame);
        }
    }
    frames.sort((a, b) => a - b);

    const currentConflictId = highlightedConflict?.id ?? activeConflictId;
    const nearestLeft = frames.filter((_frame: number): boolean => _frame < frame).reverse()[0];
    const dynamicLeftProps: any = Number.isInteger(nearestLeft) ?
        {
            onClick: () => dispatch(changeFrameAsync(nearestLeft)),
        } :
        {
            style: {
                pointerEvents: 'none',
                opacity: 0.5,
            },
        };

    const nearestRight = frames.filter((_frame: number): boolean => _frame > frame)[0];
    const dynamicRightProps: any = Number.isInteger(nearestRight) ?
        {
            onClick: () => dispatch(changeFrameAsync(nearestRight)),
        } :
        {
            style: {
                pointerEvents: 'none',
                opacity: 0.5,
            },
        };

    return (
        <>
            <div className='cvat-objects-sidebar-issues-list-header'>
                <Row justify='space-between' align='middle'>
                    <Col span={24}>
                        <Text>{`Items: ${frameIssues.length + (showGroundTruth ? frameConflicts.length : 0)}`}</Text>
                    </Col>
                    <Col span={24}>
                        <Row className='cvat-objects-sidebar-issues-toolbar' justify='space-around' align='middle'>
                            <Col>
                                <CVATTooltip title='Find the previous frame with issues'>
                                    <LeftOutlined className='cvat-issues-sidebar-previous-frame' {...dynamicLeftProps} />
                                </CVATTooltip>
                            </Col>
                            <Col>
                                <CVATTooltip title='Find the next frame with issues'>
                                    <RightOutlined className='cvat-issues-sidebar-next-frame' {...dynamicRightProps} />
                                </CVATTooltip>
                            </Col>
                            <Col>
                                <CVATTooltip title='Show/hide all issues'>
                                    {issuesHidden ? (
                                        <EyeInvisibleFilled
                                            className='cvat-issues-sidebar-hidden-issues'
                                            onClick={() => dispatch(reviewActions.switchIssuesHiddenFlag(false))}
                                        />
                                    ) : (
                                        <EyeOutlined
                                            className='cvat-issues-sidebar-shown-issues'
                                            onClick={() => dispatch(reviewActions.switchIssuesHiddenFlag(true))}
                                        />
                                    )}
                                </CVATTooltip>
                            </Col>
                            <Col>
                                <CVATTooltip title='Show/hide resolved issues'>
                                    { issuesResolvedHidden ? (
                                        <CheckCircleFilled
                                            className='cvat-issues-sidebar-hidden-resolved-status'
                                            onClick={() => (
                                                dispatch(reviewActions.switchIssuesHiddenResolvedFlag(false))
                                            )}
                                        />
                                    ) : (
                                        <CheckCircleOutlined
                                            className='cvat-issues-sidebar-hidden-resolved-status'
                                            onClick={() => (
                                                dispatch(reviewActions.switchIssuesHiddenResolvedFlag(true))
                                            )}
                                        />

                                    )}
                                </CVATTooltip>
                            </Col>
                            {
                                workspace === Workspace.REVIEW ? (
                                    <Col>
                                        <CVATTooltip title='Show Ground truth annotations and conflicts'>
                                            <Icon
                                                className={
                                                    `cvat-objects-sidebar-show-ground-truth ${showGroundTruth ? 'cvat-objects-sidebar-show-ground-truth-active' : ''}`
                                                }
                                                component={ShowGroundTruthIcon}
                                                onClick={() => {
                                                    dispatch(changeShowGroundTruth(!showGroundTruth));
                                                    dispatch(fetchAnnotationsAsync());
                                                }}
                                            />
                                        </CVATTooltip>
                                    </Col>
                                ) : null
                            }
                        </Row>
                    </Col>
                </Row>
            </div>
            <div className='cvat-objects-sidebar-issues-list'>
                {frameIssues.map(
                    (frameIssue: Issue): JSX.Element => {
                        const firstComment = frameIssue.comments[0];
                        const lastComment = frameIssue.comments.slice(-1)[0];
                        return (
                            <div
                                key={frameIssue.id}
                                id={`cvat-objects-sidebar-issue-item-${frameIssue.id}`}
                                className={
                                    `cvat-objects-sidebar-issue-item ${frameIssue.resolved ? 'cvat-objects-sidebar-issue-resolved' : ''} ${is3D && activeIssueId === frameIssue.id ? 'cvat-objects-sidebar-item-active' : ''}`
                                }
                                {...(is3D ? {
                                    role: 'button',
                                    tabIndex: 0,
                                    onClick: () => selectIssue(frameIssue),
                                    onKeyDown: (event: React.KeyboardEvent) => {
                                        if (event.key === 'Enter' || event.key === ' ') {
                                            event.preventDefault();
                                            selectIssue(frameIssue);
                                        }
                                    },
                                } : {})}
                                onMouseEnter={() => {
                                    if (is3D) {
                                        dispatch(reviewActions.highlightIssue(frameIssue.id));
                                        return;
                                    }
                                    const element = window.document.getElementById(
                                        `cvat_canvas_issue_region_${frameIssue.id}`,
                                    );
                                    if (element) {
                                        element.setAttribute('fill', 'url(#cvat_issue_region_pattern_2)');
                                    }
                                    dispatch(activateObject(null, null, null));
                                }}
                                onMouseLeave={() => {
                                    if (is3D) {
                                        dispatch(reviewActions.highlightIssue(null));
                                        return;
                                    }
                                    const element = window.document.getElementById(
                                        `cvat_canvas_issue_region_${frameIssue.id}`,
                                    );
                                    if (element) {
                                        element.setAttribute('fill', 'url(#cvat_issue_region_pattern_1)');
                                    }
                                }}
                            >
                                <Row className='cvat-objects-sidebar-issue-header' align='middle'>
                                    <Col className='cvat-objects-sidebar-issue-id'>
                                        <Text strong ellipsis title={`#${frameIssue.id}`}>
                                            {`#${frameIssue.id}`}
                                        </Text>
                                    </Col>
                                    <Col className='cvat-objects-sidebar-issue-created'>
                                        <Text type='secondary'>
                                            {`created ${dayjs(frameIssue.createdDate).fromNow()}`}
                                        </Text>
                                    </Col>
                                </Row>
                                <Row>
                                    <Paragraph ellipsis={{ rows: 2 }}>
                                        {!!firstComment?.owner?.username && (
                                            <Text strong>{`${firstComment.owner.username}: `}</Text>
                                        )}
                                        <Text>{firstComment?.message || ''}</Text>
                                    </Paragraph>
                                </Row>
                                { lastComment !== firstComment && (
                                    <>
                                        <Row justify='start'>
                                            <Col>
                                                <Text strong>&#8230;</Text>
                                            </Col>
                                        </Row>
                                        <Row>
                                            <Paragraph ellipsis={{ rows: 2 }}>
                                                {!!lastComment?.owner?.username && (
                                                    <Text strong>{`${lastComment.owner.username}: `}</Text>
                                                )}
                                                <Text>{lastComment?.message || ''}</Text>
                                            </Paragraph>
                                        </Row>
                                    </>
                                )}
                            </div>
                        );
                    },
                )}
                {showGroundTruth && frameConflicts.map(
                    (frameConflict: QualityConflict): JSX.Element => {
                        const select = navigationBlocked ? undefined : conflictActions?.get(frameConflict.id)?.select;
                        const canHighlight = is3D ? !!select : ready && activeControl === ActiveControl.CURSOR;
                        return (
                            <div
                                key={frameConflict.id}
                                id={`cvat-objects-sidebar-conflict-item-${frameConflict.id}`}
                                className={
                                    `${frameConflict.severity === ConflictSeverity.WARNING ?
                                        'cvat-objects-sidebar-warning-item' : 'cvat-objects-sidebar-conflict-item'}
                                      ${frameConflict.id === currentConflictId ? 'cvat-objects-sidebar-item-active' : ''}`
                                }
                                {...(select ? {
                                    role: 'button',
                                    tabIndex: 0,
                                    onClick: (event: React.MouseEvent) => {
                                        if (!(event.target as Element).closest('button, a')) {
                                            select();
                                        }
                                    },
                                    onKeyDown: (event: React.KeyboardEvent) => {
                                        if (event.target === event.currentTarget &&
                                            (event.key === 'Enter' || event.key === ' ')) {
                                            event.preventDefault();
                                            select();
                                        }
                                    },
                                } : {})}
                                onMouseEnter={() => {
                                    if (canHighlight) {
                                        dispatch(highlightConflict(frameConflict));
                                    }
                                }}
                                onMouseLeave={() => {
                                    dispatch(highlightConflict(null));
                                }}
                            >
                                <Row>
                                    <Text strong>
                                        {`#${frameConflict.id} • ${frameConflict.severity === ConflictSeverity.WARNING ?
                                            'Warning' : 'Conflict'}`}
                                    </Text>
                                </Row>
                                <Row>
                                    <Paragraph ellipsis={{ rows: 2 }}>
                                        {frameConflict.description}
                                    </Paragraph>
                                    <Text />
                                </Row>
                                {!!frameConflict.requirements.length && (
                                    <ConflictRequirements job={job} requirements={frameConflict.requirements} />
                                )}
                            </div>
                        );
                    },
                )}
            </div>
        </>
    );
}
