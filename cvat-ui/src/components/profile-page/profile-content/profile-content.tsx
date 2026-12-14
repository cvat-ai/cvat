// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import DeleteAccountCard from 'components/account-deletion/delete-account-card';
import UserInfoCard from './user-info-card';

function ProfileContent(): JSX.Element {
    return (
        <div className='cvat-profile-content'>
            <UserInfoCard />
            {/* PROTOTYPE: account deletion with a cooldown */}
            <div style={{ marginTop: 16 }}>
                <DeleteAccountCard />
            </div>
        </div>
    );
}

export default React.memo(ProfileContent);
