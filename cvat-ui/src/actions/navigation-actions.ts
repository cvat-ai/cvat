// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { ActionUnion, createAction } from 'utils/redux';

export enum NavigationActionTypes {
    CHANGE_LOCATION = 'CHANGE_LOCATION',
    REMEMBER_LIST_SEARCH = 'REMEMBER_LIST_SEARCH',
}

export const navigationActions = {
    changeLocation: (from: string, to: string) => createAction(
        NavigationActionTypes.CHANGE_LOCATION, { from, to },
    ),
    rememberListSearch: (pathname: string, search: string) => createAction(
        NavigationActionTypes.REMEMBER_LIST_SEARCH, { pathname, search },
    ),
};

export type NavigationActions = ActionUnion<typeof navigationActions>;
