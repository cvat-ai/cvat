// Copyright (C) 2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import _ from 'lodash';
import type { Config } from '@react-awesome-query-builder/antd';
import { config as tasksFilterConfig } from 'components/tasks-page/tasks-filter-configuration';

export const config: Partial<Config> = {
    fields: _.pick(tasksFilterConfig.fields, [
        'dimension', 'status', 'mode', 'subset', 'assignee', 'owner', 'updated_date', 'id', 'name',
    ]),
};

export {
    localStorageRecentCapacity, localStorageRecentKeyword, predefinedFilterValues,
} from 'components/tasks-page/tasks-filter-configuration';
