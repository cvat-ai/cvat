import { ObjectState } from 'cvat-core-wrapper';

export const OBJECTS_SIDEBAR_EXPAND_Z_LAYER_EVENT = 'cvat.objects-sidebar.expand-z-layer';
export const OBJECTS_SIDEBAR_OPEN_Z_LAYER_EVENT = 'cvat.objects-sidebar.open-z-layer';
export const OBJECTS_SIDEBAR_OPEN_EVENT = 'cvat.objects-sidebar.open';

export function scrollAndExpandState(
    state: ObjectState,
    expandObject: (objectState: ObjectState) => void,
): void {
    expandObject(state);
    // The virtual list owns mounting, measurement, and scrolling; never scroll a stale DOM row directly.
    window.dispatchEvent(new CustomEvent(OBJECTS_SIDEBAR_OPEN_EVENT));
    window.dispatchEvent(new CustomEvent(OBJECTS_SIDEBAR_EXPAND_Z_LAYER_EVENT, {
        detail: {
            clientID: state.clientID,
            parentID: state.parentID,
        },
    }));
}

export function openZLayerInObjectsSidebar(): void {
    window.dispatchEvent(new CustomEvent(OBJECTS_SIDEBAR_OPEN_Z_LAYER_EVENT));
}
