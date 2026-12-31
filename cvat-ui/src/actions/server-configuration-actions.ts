// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { ActionUnion, createAction, ThunkAction } from 'utils/redux';
import { getCore, SerializedServerConfiguration } from 'cvat-core-wrapper';

const core = getCore();

export enum ServerConfigurationActionTypes {
    GET_SERVER_CONFIGURATION = 'GET_SERVER_CONFIGURATION',
    GET_SERVER_CONFIGURATION_SUCCESS = 'GET_SERVER_CONFIGURATION_SUCCESS',
    GET_SERVER_CONFIGURATION_FAILED = 'GET_SERVER_CONFIGURATION_FAILED',
}

const serverConfigurationActions = {
    getServerConfiguration: () => createAction(ServerConfigurationActionTypes.GET_SERVER_CONFIGURATION),
    getServerConfigurationSuccess: (configuration: SerializedServerConfiguration) => (
        createAction(ServerConfigurationActionTypes.GET_SERVER_CONFIGURATION_SUCCESS, { configuration })
    ),
    getServerConfigurationFailed: (error: any) => (
        createAction(ServerConfigurationActionTypes.GET_SERVER_CONFIGURATION_FAILED, { error })
    ),
};

export type ServerConfigurationActions = ActionUnion<typeof serverConfigurationActions>;

export const getServerConfigurationAsync = (): ThunkAction => async (dispatch): Promise<void> => {
    dispatch(serverConfigurationActions.getServerConfiguration());

    try {
        const configuration = await core.server.configuration();
        dispatch(serverConfigurationActions.getServerConfigurationSuccess(configuration));
    } catch (error) {
        dispatch(serverConfigurationActions.getServerConfigurationFailed(error));
    }
};
