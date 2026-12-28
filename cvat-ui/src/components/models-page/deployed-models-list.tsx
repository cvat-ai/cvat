// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import { chunk } from 'lodash';
import { Row, Col } from 'antd/lib/grid';
import Pagination from 'antd/lib/pagination';
import { MLModel } from 'cvat-core-wrapper';
import dimensions from 'utils/dimensions';
import BulkWrapper from 'components/bulk-wrapper';
import { ModelsQuery, SelectedResourceType } from 'reducers';

import AddAIIntegrationCard from './add-ai-integration-card';
import DeployedModelItem from './deployed-model-item';

interface Props {
    query: ModelsQuery;
    models: MLModel[];
    totalCards: number;
    showIntegrationCard: boolean;
    onChangePage: (page: number, pageSize: number) => void;
}

export default function DeployedModelsListComponent(props: Readonly<Props>): JSX.Element {
    const {
        query, models, totalCards, showIntegrationCard, onChangePage,
    } = props;
    const { page, pageSize } = query;

    const selectableModels = models.filter((model) => model.isSelectable);
    const modelIdToIndex = new Map<string | number, number>();
    selectableModels.forEach((model, index) => modelIdToIndex.set(model.id, index));

    return (
        <>
            <Row justify='center' align='top' className='cvat-resource-list-wrapper'>
                <Col {...dimensions} className='cvat-models-list cvat-resource-card-list'>
                    <BulkWrapper
                        currentResourceIds={selectableModels.map((model) => model.id)}
                        resourceType={SelectedResourceType.MODELS}
                    >
                        {(selectProps) => {
                            const cards = models.map((model) => (
                                <Col
                                    span={6}
                                    key={`model-${model.id}`}
                                    className='cvat-models-list-column cvat-resource-card-list-column'
                                >
                                    <DeployedModelItem
                                        model={model}
                                        {...selectProps(model.id, modelIdToIndex.get(model.id) ?? 0)}
                                    />
                                </Col>
                            ));

                            if (showIntegrationCard) {
                                cards.unshift(
                                    <Col
                                        span={6}
                                        key='add-ai-integration'
                                        className='cvat-models-list-column cvat-resource-card-list-column'
                                    >
                                        <AddAIIntegrationCard />
                                    </Col>,
                                );
                            }

                            return chunk(cards, 4).map((row) => (
                                <Row key={row[0].key} className='cvat-models-list-row cvat-resource-card-list-row'>
                                    {row}
                                </Row>
                            ));
                        }}
                    </BulkWrapper>
                </Col>
            </Row>
            {totalCards > Number(showIntegrationCard) && (
                <Row justify='center' align='middle' className='cvat-resource-pagination-wrapper'>
                    <Pagination
                        className='cvat-models-pagination'
                        onChange={onChangePage}
                        total={totalCards}
                        current={page}
                        pageSize={pageSize}
                        pageSizeOptions={[12, 24, 48, 96]}
                        showQuickJumper
                        showSizeChanger
                    />
                </Row>
            )}
        </>
    );
}
