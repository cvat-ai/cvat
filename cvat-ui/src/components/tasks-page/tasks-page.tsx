// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import './styles.scss';
import { useDispatch, useSelector } from 'react-redux';
import { shallowEqual } from 'utils/redux';
import React, { useEffect, useCallback } from 'react';
import { useHistory, useLocation } from 'react-router';
import Spin from 'antd/lib/spin';
import { Col, Row } from 'antd/lib/grid';
import Pagination from 'antd/lib/pagination';

import { TasksQuery, CombinedState, SelectedResourceType } from 'reducers';
import { updateHistoryFromQuery } from 'components/resource-sorting-filtering';
import TaskListContainer from 'containers/tasks-page/tasks-list';
import { getTasksAsync } from 'actions/tasks-actions';
import { anySearch } from 'utils/any-search';
import { useResourceQuery } from 'utils/hooks';
import { selectionActions } from 'actions/selection-actions';

import TopBar from './top-bar';
import EmptyListComponent from './empty-list';

interface Props {
    fetching: boolean;
    importing: boolean;
    query: TasksQuery;
    count: number;
    bulkFetching: boolean;
}

function TasksPageComponent(props: Readonly<Props>): JSX.Element {
    const {
        query: storedQuery, fetching, importing, count, bulkFetching,
    } = props;

    const dispatch = useDispatch();
    const history = useHistory();
    const location = useLocation();

    const { currentTasks, deletedTasks, selectedCount } = useSelector((state: CombinedState) => ({
        currentTasks: state.tasks.current,
        deletedTasks: state.tasks.activities.deletes,
        selectedCount: state.tasks.selected.length,
    }), shallowEqual);

    const onSelectAll = useCallback(() => {
        dispatch(selectionActions.selectResources(
            currentTasks.map((t) => t.id).filter((id) => !deletedTasks[id]),
            SelectedResourceType.TASKS,
        ));
    }, [currentTasks, deletedTasks]);

    const query = useResourceQuery<TasksQuery>(storedQuery);
    const {
        id, projectId, page, pageSize, filter, search, sort,
    } = query;

    useEffect(() => {
        dispatch(getTasksAsync({
            id, projectId, page, pageSize, filter, search, sort,
        }));
    }, [dispatch, id, projectId, page, pageSize, filter, search, sort]);

    function setQuery(changes: Partial<TasksQuery>): void {
        const nextQuery = { ...query, page: 1, ...changes };
        const nextSearch = updateHistoryFromQuery(nextQuery);
        if (nextSearch === location.search) {
            dispatch(getTasksAsync(nextQuery));
        } else {
            history.replace({ search: nextSearch });
        }
    }

    const isAnySearch = anySearch<TasksQuery>(query);

    const content = count ? (
        <>
            <TaskListContainer />
            <Row justify='center' align='middle' className='cvat-resource-pagination-wrapper'>
                <Col md={22} lg={18} xl={16} xxl={14}>
                    <Pagination
                        className='cvat-tasks-pagination'
                        onChange={(nextPage, size) => setQuery({ page: nextPage, pageSize: size })}
                        total={count}
                        pageSize={pageSize}
                        current={page}
                        showQuickJumper
                        showSizeChanger
                    />
                </Col>
            </Row>
        </>
    ) : (
        <EmptyListComponent notFound={isAnySearch} />
    );

    return (
        <div className='cvat-tasks-page'>
            <TopBar
                onApplySearch={(value) => setQuery({ search: value })}
                onApplyFilter={(value) => setQuery({ filter: value })}
                onApplySorting={(value) => setQuery({ sort: value })}
                query={query}
                importing={importing}
                selectedCount={selectedCount}
                onSelectAll={onSelectAll}
            />
            { fetching && !bulkFetching ? (
                <div className='cvat-empty-tasks-list'>
                    <Spin size='large' className='cvat-spinner' />
                </div>
            ) : content }
        </div>
    );
}

export default React.memo(TasksPageComponent);
