// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useState, useEffect, useRef } from 'react';
import { SelectValue, RefSelectProps } from 'antd/lib/select';
import Autocomplete from 'antd/lib/auto-complete';
import Input from 'antd/lib/input';
import debounce from 'lodash/debounce';

import {
    MembershipRole, Organization, User, ServerError,
} from 'cvat-core-wrapper';
import { handleDropdownKeyDown } from 'utils/dropdown-utils';

interface Props {
    organization: Organization;
    value: User | null;
    className?: string;
    onSelect: (user: User | null) => void;
}

const MAINTAINERS_FILTER = JSON.stringify({
    and: [
        { '==': [{ var: 'role' }, MembershipRole.MAINTAINER] },
        { '==': [{ var: 'is_active' }, true] },
    ],
});

async function fetchMaintainers(organization: Organization, search?: string): Promise<User[]> {
    const members = await organization.members({
        ...(search ? { search } : {}),
        filter: MAINTAINERS_FILTER,
        page: 1,
        pageSize: 10,
    });

    // PROTOTYPE: a deactivated user cannot become the owner (the server refuses it too)
    return members.map((member) => member.user).filter((user) => user.isActive !== false);
}

const searchMaintainers = debounce(
    (organization: Organization, searchValue: string, setMaintainers: (users: User[]) => void): void => {
        fetchMaintainers(organization, searchValue).then(setMaintainers).catch((error: unknown) => {
            if (!(error instanceof ServerError && error.code === 401)) {
                throw error;
            }
        });
    }, 500,
);

export default function MaintainerSelector(props: Readonly<Props>): JSX.Element {
    const {
        organization, value, className, onSelect,
    } = props;
    const [searchPhrase, setSearchPhrase] = useState('');
    const [initialMaintainers, setInitialMaintainers] = useState<User[]>([]);
    const [maintainers, setMaintainers] = useState<User[]>([]);
    const autocompleteRef = useRef<RefSelectProps | null>(null);

    useEffect(() => {
        fetchMaintainers(organization).then(setInitialMaintainers);
    }, [organization]);

    useEffect(() => {
        setMaintainers(initialMaintainers);
    }, [initialMaintainers]);

    useEffect(() => {
        if (searchPhrase) {
            searchMaintainers(organization, searchPhrase, setMaintainers);
        } else {
            setMaintainers(initialMaintainers);
        }
    }, [searchPhrase]);

    const onBlur = (): void => {
        if (!searchPhrase && value) {
            onSelect(null);
        } else if (searchPhrase) {
            const potentialMaintainers = maintainers.filter((user) => user.username.includes(searchPhrase));
            if (potentialMaintainers.length === 1) {
                setSearchPhrase(potentialMaintainers[0].username);
                if (value?.id !== potentialMaintainers[0].id) {
                    onSelect(potentialMaintainers[0]);
                }
            } else {
                setSearchPhrase(value?.username || '');
            }
        }
    };

    const handleSelect = (_value: SelectValue): void => {
        const user = maintainers.find((maintainer) => maintainer.id === +(_value as string)) ?? null;
        if ((user?.id || null) !== (value?.id || null)) {
            onSelect(user);
        }
    };

    useEffect(() => {
        setSearchPhrase(value?.username || '');
    }, [value]);

    const combinedClassName = className ?
        `${className} cvat-organization-maintainer-search-field` :
        'cvat-organization-maintainer-search-field';
    return (
        <Autocomplete
            ref={autocompleteRef}
            value={searchPhrase}
            placeholder='Select a maintainer'
            onSearch={setSearchPhrase}
            onSelect={handleSelect}
            onBlur={onBlur}
            onKeyDown={handleDropdownKeyDown}
            className={combinedClassName}
            popupClassName='cvat-organization-maintainer-search-dropdown'
            options={maintainers.map((user) => ({
                value: user.id.toString(),
                label: user.username,
            }))}
        >
            <Input onPressEnter={() => autocompleteRef.current?.blur()} />
        </Autocomplete>
    );
}
