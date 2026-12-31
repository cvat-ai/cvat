// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { SerializedAccountPendingDeletion, ServerError } from 'cvat-core-wrapper';
import { PendingAccountDeletion } from 'reducers';
import dayjs from 'utils/dayjs-wrapper';

export function parsePendingDeletionError(error: unknown): PendingAccountDeletion | null {
    if (!(error instanceof ServerError)) {
        return null;
    }

    const data = error.data as Partial<SerializedAccountPendingDeletion> | null;
    if (data?.code !== 'account_pending_deletion') {
        return null;
    }

    const { username, deletion_date: deletionDate, ticket } = data as SerializedAccountPendingDeletion;
    return { username, deletionDate, ticket };
}

export function formatDeletionDate(date: dayjs.ConfigType): string {
    return dayjs(date).format('D MMMM YYYY');
}
