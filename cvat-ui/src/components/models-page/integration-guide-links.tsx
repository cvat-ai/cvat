// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';

interface GuideLink {
    label: string;
    url: string;
    description: string;
}

export default function IntegrationGuideLinks({ links }: Readonly<{ links: GuideLink[] }>): JSX.Element {
    return (
        <ul className='cvat-ai-integration-guide-links'>
            {links.map(({ label, url, description }) => (
                <li key={url}>
                    <a href={url} target='_blank' rel='noopener noreferrer'>
                        <strong>{label}</strong>
                        <span>{description}</span>
                    </a>
                </li>
            ))}
        </ul>
    );
}
