// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { BoundariesActions, BoundariesActionTypes } from 'actions/boundaries-actions';
import { ServerConfigurationActions, ServerConfigurationActionTypes } from 'actions/server-configuration-actions';
import { ServerConfigurationState } from '.';

const defaultState: ServerConfigurationState = {
    data: null,
    fetching: false,
    initialized: false,
};

export default function (
    state: ServerConfigurationState = defaultState,
    action: ServerConfigurationActions | BoundariesActions,
): ServerConfigurationState {
    switch (action.type) {
        case ServerConfigurationActionTypes.GET_SERVER_CONFIGURATION: {
            return {
                ...state,
                fetching: true,
                initialized: false,
            };
        }
        case ServerConfigurationActionTypes.GET_SERVER_CONFIGURATION_SUCCESS: {
            return {
                ...state,
                fetching: false,
                initialized: true,
                data: action.payload.configuration,
            };
        }
        case ServerConfigurationActionTypes.GET_SERVER_CONFIGURATION_FAILED: {
            return {
                ...state,
                fetching: false,
                initialized: true,
            };
        }
        case BoundariesActionTypes.RESET_AFTER_ERROR: {
            return {
                ...defaultState,
            };
        }
        default:
            return state;
    }
}
