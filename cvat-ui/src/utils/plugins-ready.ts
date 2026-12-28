// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

/**
 * Awaiting this promise only guarantees that synchronous part of the listeners for this
 * event is completed.
 */
export const pluginsReady = new Promise<void>((resolve) => {
    window.addEventListener('plugins.ready', () => resolve(), { once: true });
});
