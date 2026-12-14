// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

// PROTOTYPE: account deletion with a cooldown

import React from 'react';
import Tooltip from 'antd/lib/tooltip';

import { User } from 'cvat-core-wrapper';

type AnyUser = User | { is_active?: boolean | null } | null | undefined;

// cvat-core gives a User for tasks, jobs and members, but the raw server object for projects.
// Strictly false: cvat-core uses null when the server did not send the field.
export function isUserDeactivated(user: AnyUser): boolean {
    if (!user) return false;
    const isActive = user instanceof User ? user.isActive : (user as { is_active?: boolean | null }).is_active;
    return isActive === false;
}

interface Props {
    user?: AnyUser;
}

export default function DeactivatedTag({ user }: Readonly<Props>): JSX.Element | null {
    if (!isUserDeactivated(user)) {
        return null;
    }

    // usernames can't contain spaces or brackets, so the suffix can't be mistaken for a part of the name
    return (
        <>
            {' '}
            <Tooltip title='This account is deactivated'>
                <span className='cvat-deactivated-user-label'>(deactivated)</span>
            </Tooltip>
        </>
    );
}
