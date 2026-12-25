// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { NavigationActions, NavigationActionTypes } from 'actions/navigation-actions';
import { AuthActions, AuthActionTypes } from 'actions/auth-actions';
import { OrganizationActions, OrganizationActionsTypes } from 'actions/organization-actions';
import config from 'config';
import { NavigationState } from '.';

const defaultState: NavigationState = {
    prevLocation: null,
    listSearchByPath: {},
};

export default function (
    state: NavigationState = defaultState,
    action: NavigationActions | AuthActions | OrganizationActions,
): NavigationState {
    switch (action.type) {
        case NavigationActionTypes.CHANGE_LOCATION: {
            const { BLACKLISTED_GO_BACK_PATHS } = config;
            const { from, to } = action.payload;

            if (from === to) {
                return state;
            }

            for (const path of BLACKLISTED_GO_BACK_PATHS) {
                if (path.test(from)) {
                    return {
                        ...state,
                        prevLocation: null,
                    };
                }
            }

            return {
                ...state,
                prevLocation: from,
            };
        }
        case NavigationActionTypes.REMEMBER_LIST_SEARCH: {
            const { pathname, search } = action.payload;
            if ((state.listSearchByPath[pathname] ?? '') === search) {
                return state;
            }

            return { ...state, listSearchByPath: { ...state.listSearchByPath, [pathname]: search } };
        }
        case AuthActionTypes.LOGOUT_SUCCESS:
        case OrganizationActionsTypes.ACTIVATE_ORGANIZATION_SUCCESS:
            return { ...state, listSearchByPath: {} };
        default:
            return state;
    }
}
