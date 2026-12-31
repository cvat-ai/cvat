// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import DeleteAccountCard from './delete-account-card';
import UserInfoCard from './user-info-card';

function ProfileContent(): JSX.Element {
    return (
        <div className='cvat-profile-content'>
            <UserInfoCard />
            <DeleteAccountCard />
        </div>
    );
}

export default React.memo(ProfileContent);
