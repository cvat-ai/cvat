// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import type { Issue } from 'cvat-core-wrapper';
import { Workspace } from 'reducers';

export const DRAFT_ISSUE_ID = 0;

export function visibleFrameIssues(issues: Issue[], hidden: boolean, resolvedHidden: boolean): Issue[] {
    if (hidden) return [];
    return resolvedHidden ? issues.filter((issue) => !issue.resolved) : issues;
}

export function showIssueGeometry(issue: Issue, selectedId: number | null, highlightedId: number | null): boolean {
    return !issue.resolved || issue.id === selectedId || issue.id === highlightedId;
}

export function isIssueCuboidHighlighted(
    id: number, activeId: number | null, highlightedId: number | null, workspace: Workspace,
): boolean {
    return id === highlightedId || (workspace !== Workspace.REVIEW && id === activeId);
}
