// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useEffect, useState } from 'react';
import Input from 'antd/lib/input';

interface Props {
    className: string;
    search: string | null;
    onSearch(value: string): void;
}

export function ResourceSearch({ className, search, onSearch }: Readonly<Props>): JSX.Element {
    const [draft, setDraft] = useState(search);

    useEffect(() => {
        setDraft(search);
    }, [search]);

    return (
        <Input.Search
            className={className}
            enterButton
            placeholder='Search ...'
            value={draft ?? ''}
            onChange={(event) => setDraft(event.target.value)}
            onSearch={onSearch}
        />
    );
}
