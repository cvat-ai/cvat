// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import _ from 'lodash';
import type { Config } from '@react-awesome-query-builder/antd';
import {
    config as jobsFilterConfig, predefinedFilterValues as jobQuickFilters,
} from 'components/jobs-page/jobs-filter-configuration';

const { fields } = jobsFilterConfig;

export const config: Partial<Config> = {
    fields: {
        ..._.pick(fields, ['state', 'stage', 'dimension', 'assignee']),
        updatedDate: fields.updated_date,
        type: { ...fields.type, label: 'Type' },
        ..._.pick(fields, ['id', 'parent_job_id']),
    },
};

export { localStorageRecentCapacity, localStorageRecentKeyword } from 'components/jobs-page/jobs-filter-configuration';

export const excludeReplicasRule = { '!': { var: 'parent_job_id' } };
export const predefinedFilterValues = {
    ...jobQuickFilters,
    'Not a replica': JSON.stringify({ and: [excludeReplicasRule] }),
};
