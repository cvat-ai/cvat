// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { User } from 'cvat-core-wrapper';

export function formatUsername(user: User): string {
    return user.isActive === false ? `${user.username} (deactivated)` : user.username;
}
