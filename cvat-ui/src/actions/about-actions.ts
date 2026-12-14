// Copyright (C) 2020-2022 Intel Corporation
//
// SPDX-License-Identifier: MIT

import { ActionUnion, createAction, ThunkAction } from 'utils/redux';
import { AboutData, getCore } from 'cvat-core-wrapper';

const core = getCore();

export enum AboutActionTypes {
    GET_ABOUT = 'GET_ABOUT',
    GET_ABOUT_SUCCESS = 'GET_ABOUT_SUCCESS',
    GET_ABOUT_FAILED = 'GET_ABOUT_FAILED',
}

const aboutActions = {
    getAbout: () => createAction(AboutActionTypes.GET_ABOUT),
    getAboutSuccess: (server: AboutData, configuration: Record<string, any>) => createAction(
        AboutActionTypes.GET_ABOUT_SUCCESS, { server, configuration },
    ),
    getAboutFailed: (error: any) => createAction(AboutActionTypes.GET_ABOUT_FAILED, { error }),
};

export type AboutActions = ActionUnion<typeof aboutActions>;

export const getAboutAsync = (): ThunkAction => async (dispatch): Promise<void> => {
    dispatch(aboutActions.getAbout());

    try {
        // PROTOTYPE: the server configuration is loaded together with about
        const [about, configuration] = await Promise.all([
            core.server.about(),
            core.server.configuration().catch(() => ({})),
        ]);
        dispatch(aboutActions.getAboutSuccess(about, configuration));
    } catch (error) {
        dispatch(aboutActions.getAboutFailed(error));
    }
};
