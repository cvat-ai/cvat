// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { BoundariesActions, BoundariesActionTypes } from 'actions/boundaries-actions';
import { AuthActions, AuthActionTypes } from 'actions/auth-actions';
import { AuthState } from '.';

const defaultState: AuthState = {
    initialized: false,
    fetching: false,
    user: null,
    showChangePasswordDialog: false,
    hasEmailVerificationBeenSent: false,
    pendingDeletion: null,
    apiTokens: {
        fetching: false,
        current: [],
        count: 0,
    },
};

export default function (state = defaultState, action: AuthActions | BoundariesActions): AuthState {
    switch (action.type) {
        case AuthActionTypes.AUTHENTICATED_REQUEST:
            return {
                ...state,
                fetching: true,
                initialized: false,
            };
        case AuthActionTypes.AUTHENTICATED_SUCCESS:
            return {
                ...state,
                initialized: true,
                fetching: false,
                user: action.payload.user,
            };
        case AuthActionTypes.AUTHENTICATED_FAILED:
            return {
                ...state,
                fetching: false,
                initialized: true,
            };
        case AuthActionTypes.LOGIN:
            return {
                ...state,
                fetching: true,
            };
        case AuthActionTypes.LOGIN_SUCCESS:
            return {
                ...state,
                fetching: false,
                user: action.payload.user,
                hasEmailVerificationBeenSent: false,
            };
        case AuthActionTypes.LOGIN_FAILED: {
            const { hasEmailVerificationBeenSent } = action.payload;
            return {
                ...state,
                fetching: false,
                hasEmailVerificationBeenSent,
            };
        }
        case AuthActionTypes.SHOW_PENDING_ACCOUNT_DELETION:
            return {
                ...state,
                fetching: false,
                pendingDeletion: action.payload.pendingDeletion,
            };
        case AuthActionTypes.HIDE_PENDING_ACCOUNT_DELETION:
        case AuthActionTypes.CANCEL_ACCOUNT_DELETION_SUCCESS:
            return {
                ...state,
                pendingDeletion: null,
            };
        case AuthActionTypes.LOGOUT:
            return {
                ...state,
                fetching: true,
            };
        case AuthActionTypes.LOGOUT_SUCCESS:
            return {
                ...state,
                fetching: false,
                user: null,
            };
        case AuthActionTypes.REGISTER:
            return {
                ...state,
                fetching: true,
                user: null,
            };
        case AuthActionTypes.REGISTER_SUCCESS:
            return {
                ...state,
                fetching: false,
                initialized: false,
            };
        case AuthActionTypes.REGISTER_FAILED:
            return {
                ...state,
                fetching: false,
            };
        case AuthActionTypes.CHANGE_PASSWORD:
            return {
                ...state,
                fetching: true,
            };
        case AuthActionTypes.CHANGE_PASSWORD_SUCCESS:
            return {
                ...state,
                fetching: false,
                showChangePasswordDialog: false,
            };
        case AuthActionTypes.CHANGE_PASSWORD_FAILED:
            return {
                ...state,
                fetching: false,
            };
        case AuthActionTypes.REQUEST_PASSWORD_RESET:
            return {
                ...state,
                fetching: true,
            };
        case AuthActionTypes.REQUEST_PASSWORD_RESET_SUCCESS:
            return {
                ...state,
                fetching: false,
            };
        case AuthActionTypes.REQUEST_PASSWORD_RESET_FAILED:
            return {
                ...state,
                fetching: false,
            };
        case AuthActionTypes.RESET_PASSWORD:
            return {
                ...state,
                fetching: true,
            };
        case AuthActionTypes.RESET_PASSWORD_SUCCESS:
            return {
                ...state,
                fetching: false,
            };
        case AuthActionTypes.RESET_PASSWORD_FAILED:
            return {
                ...state,
                fetching: false,
            };
        case AuthActionTypes.UPDATE_USER:
            return {
                ...state,
                fetching: true,
            };
        case AuthActionTypes.UPDATE_USER_SUCCESS:
            return {
                ...state,
                fetching: false,
                user: action.payload.user,
            };
        case AuthActionTypes.UPDATE_USER_FAILED:
            return {
                ...state,
                fetching: false,
            };
        case AuthActionTypes.GET_API_TOKENS:
        case AuthActionTypes.CREATE_API_TOKEN:
        case AuthActionTypes.UPDATE_API_TOKEN:
        case AuthActionTypes.REVOKE_API_TOKEN:
            return {
                ...state,
                apiTokens: {
                    ...state.apiTokens,
                    fetching: true,
                },
            };
        case AuthActionTypes.GET_API_TOKENS_SUCCESS:
            return {
                ...state,
                apiTokens: {
                    fetching: false,
                    current: action.payload.tokens,
                    count: action.payload.count,
                },
            };
        case AuthActionTypes.CREATE_API_TOKEN_SUCCESS:
            return {
                ...state,
                apiTokens: {
                    ...state.apiTokens,
                    fetching: false,
                    current: [...state.apiTokens.current, action.payload.token],
                },
            };
        case AuthActionTypes.UPDATE_API_TOKEN_SUCCESS: {
            const updatedToken = action.payload.token;
            return {
                ...state,
                apiTokens: {
                    ...state.apiTokens,
                    fetching: false,
                    current: state.apiTokens.current.map((token) => (
                        token.id === updatedToken.id ? updatedToken : token
                    )),
                },
            };
        }
        case AuthActionTypes.REVOKE_API_TOKEN_SUCCESS: {
            const { token } = action.payload;
            return {
                ...state,
                apiTokens: {
                    ...state.apiTokens,
                    fetching: false,
                    current: state.apiTokens.current.filter((_token) => _token.id !== token.id),
                },
            };
        }
        case AuthActionTypes.GET_API_TOKENS_FAILED:
        case AuthActionTypes.CREATE_API_TOKEN_FAILED:
        case AuthActionTypes.UPDATE_API_TOKEN_FAILED:
        case AuthActionTypes.REVOKE_API_TOKEN_FAILED:
            return {
                ...state,
                apiTokens: {
                    ...state.apiTokens,
                    fetching: false,
                },
            };
        case BoundariesActionTypes.RESET_AFTER_ERROR: {
            return { ...defaultState };
        }
        default:
            return state;
    }
}
