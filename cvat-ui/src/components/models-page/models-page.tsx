// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import './styles.scss';
import React, { useCallback, useEffect } from 'react';
import { useHistory } from 'react-router';
import { useDispatch, useSelector } from 'react-redux';
import { shallowEqual } from 'utils/redux';
import { getModelsAsync } from 'actions/models-actions';
import { updateHistoryFromQuery } from 'components/resource-sorting-filtering';
import Spin from 'antd/lib/spin';

import { CombinedState, ModelsQuery, SelectedResourceType } from 'reducers';
import { useResourceQuery } from 'utils/hooks';
import { selectionActions } from 'actions/selection-actions';
import DeployedModelsList from './deployed-models-list';
import EmptyListComponent from './empty-list';
import TopBar from './top-bar';
import { filterModels } from './model-list';

function ModelsPageComponent(): JSX.Element {
    const history = useHistory();
    const dispatch = useDispatch();
    const {
        fetching,
        query,
        bulkFetching,
        interactors,
        detectors,
        trackers,
        reid,
        selectedCount,
    } = useSelector((state: CombinedState) => ({
        fetching: state.models.fetching,
        query: state.models.query,
        bulkFetching: state.bulkActions.fetching,
        interactors: state.models.interactors,
        detectors: state.models.detectors,
        trackers: state.models.trackers,
        reid: state.models.reid,
        selectedCount: state.models.selected.length,
    }), shallowEqual);

    const updatedQuery = useResourceQuery<ModelsQuery>(query, { pageSize: 12 });

    const allModels = [...interactors, ...detectors, ...trackers, ...reid];
    const filteredModels = filterModels(allModels, updatedQuery);
    const isSearchingOrFiltering = Boolean(updatedQuery.search?.trim() || updatedQuery.filter);
    const integrationCardCount = isSearchingOrFiltering ? 0 : 1;
    const showIntegrationCard = !isSearchingOrFiltering && (updatedQuery.page === 1 || !filteredModels.length);
    const totalCards = filteredModels.length + integrationCardCount;
    // The integration card occupies the first position in the unfiltered grid.
    const models = filteredModels.slice(
        Math.max(0, (updatedQuery.page - 1) * updatedQuery.pageSize - integrationCardCount),
        updatedQuery.page * updatedQuery.pageSize - integrationCardCount,
    );

    const setQuery = useCallback((nextQuery: ModelsQuery): void => {
        const search = updateHistoryFromQuery(nextQuery);
        if (search !== history.location.search) {
            history.push({ ...history.location, search });
        }
    }, [history]);

    useEffect(() => {
        dispatch(getModelsAsync());
    }, []);

    useEffect(() => {
        const pages = Math.max(1, Math.ceil(totalCards / updatedQuery.pageSize));
        if (!fetching && updatedQuery.page > pages) {
            setQuery({ ...updatedQuery, page: 1 });
        }
    }, [fetching, totalCards, updatedQuery.page, updatedQuery.pageSize]);

    const onSelectAll = useCallback(() => {
        dispatch(selectionActions.selectResources(
            models.filter((model) => model.isSelectable).map((model) => model.id),
            SelectedResourceType.MODELS,
        ));
    }, [models]);

    return (
        <div className='cvat-models-page'>
            <TopBar
                query={updatedQuery}
                selectedCount={selectedCount}
                onSelectAll={onSelectAll}
                onApplySearch={(search: string | null) => {
                    setQuery({
                        ...updatedQuery,
                        search: search?.trim() || null,
                        page: 1,
                    });
                }}
                onApplyFilter={(filter: string | null) => {
                    setQuery({
                        ...updatedQuery,
                        filter,
                        page: 1,
                    });
                }}
                onApplySorting={(sorting: string | null) => {
                    setQuery({
                        ...updatedQuery,
                        sort: sorting,
                        page: 1,
                    });
                }}
            />
            { fetching && !bulkFetching ? (
                <div className='cvat-empty-models-list'>
                    <Spin size='large' className='cvat-spinner' />
                </div>
            ) : (
                <>
                    <DeployedModelsList
                        query={updatedQuery}
                        models={models}
                        totalCards={totalCards}
                        showIntegrationCard={showIntegrationCard}
                        onChangePage={(page: number, pageSize: number) => setQuery({
                            ...updatedQuery,
                            page,
                            pageSize,
                        })}
                    />
                    {isSearchingOrFiltering && !filteredModels.length && <EmptyListComponent />}
                </>
            )}
        </div>
    );
}

export default React.memo(ModelsPageComponent);
