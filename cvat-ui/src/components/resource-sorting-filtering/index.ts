// Copyright (C) 2022 Intel Corporation
//
// SPDX-License-Identifier: MIT

import './styles.scss';
import { updateHistoryFromQuery } from 'utils/resource-query';
import SortingComponent, { getSortLabel } from './sorting';
import ResourceFilterHOC from './filtering';
import { ResourceSearch } from './resource-search';
import { ResourceSelectionInfo } from './resource-selection-info';

const defaultVisibility = {
    predefined: false,
    recent: false,
    builder: false,
    sorting: false,
};

export {
    SortingComponent,
    getSortLabel,
    ResourceFilterHOC,
    ResourceSearch,
    ResourceSelectionInfo,
    defaultVisibility,
    updateHistoryFromQuery,
};
