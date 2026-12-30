// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import Button from 'antd/lib/button';
import DatePicker from 'antd/lib/date-picker';
import { DownloadOutlined } from '@ant-design/icons';

import type { ProjectOrTaskOrJob } from 'cvat-core-wrapper';
import { ResourcePageNavigation } from 'components/common/resource-breadcrumb';

interface Props {
    onExportEvents(): void;
    onUpdateTimePeriod(from: Date | null, to: Date | null): void;
    resource: ProjectOrTaskOrJob | null;
    exporting: boolean;
    fetching: boolean;
}

function AnalyticsPageHeader(props: Props): JSX.Element {
    const {
        onUpdateTimePeriod,
        onExportEvents,
        resource,
        exporting,
        fetching,
    } = props;

    return (
        <ResourcePageNavigation
            resource={resource}
            section='Analytics'
            loading={fetching}
            actions={resource && (
                <div>
                    <DatePicker.RangePicker
                        placeholder={['UTC start date', 'UTC end date']}
                        className='cvat-analytics-date-picker'
                        onChange={(value) => {
                            if (value) {
                                const [from, to] = value;
                                if (from && to) {
                                    onUpdateTimePeriod(from.toDate(), to.toDate());
                                }
                            } else {
                                onUpdateTimePeriod(null, null);
                            }
                        }}
                    />
                    <Button
                        className='cvat-analytics-export-button'
                        disabled={fetching || exporting}
                        loading={exporting}
                        type='link'
                        icon={<DownloadOutlined />}
                        onClick={onExportEvents}
                    >
                        Export events
                    </Button>
                </div>
            )}
        />
    );
}

export default React.memo(AnalyticsPageHeader);
