// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { useEffect } from 'react';

export default function useOutsideClick(visible: boolean, onClose: () => void): void {
    useEffect(() => {
        if (!visible) return undefined;

        function handleClick(event: MouseEvent): void {
            const path = event.composedPath();
            const insideApp = path.some((element) => element instanceof HTMLElement && element.id === 'root');
            const onButton = path.some((element) => element instanceof HTMLElement && element.classList.contains('ant-btn'));
            if (insideApp && !onButton) onClose();
        }

        window.addEventListener('click', handleClick);
        return () => window.removeEventListener('click', handleClick);
    }, [visible, onClose]);
}
