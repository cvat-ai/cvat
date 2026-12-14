// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import './styles.scss';
import 'react-grid-layout/css/styles.css';

import React, {
    useCallback, useEffect, useRef, useState,
} from 'react';
import { useSelector } from 'react-redux';
import RGL, { WidthProvider } from 'react-grid-layout';
import PropTypes from 'prop-types';
import { isEqual } from 'lodash';
import Layout from 'antd/lib/layout';
import {
    CloseOutlined,
    DragOutlined,
    FullscreenExitOutlined,
    FullscreenOutlined,
    PicCenterOutlined,
    PlusOutlined,
    ReloadOutlined,
} from '@ant-design/icons';

import config from 'config';
import { registerComponentShortcuts } from 'actions/shortcuts-actions';
import { Canvas } from 'cvat-canvas-wrapper';
import { Canvas3d } from 'cvat-canvas3d-wrapper';
import { DimensionType } from 'cvat-core-wrapper';
import { CombinedState } from 'reducers';
import CanvasWrapperComponent from 'components/annotation-page/canvas/views/canvas2d/canvas-wrapper';
import CanvasWrapper3DComponent, {
    PerspectiveViewComponent,
    TopViewComponent,
    SideViewComponent,
    FrontViewComponent,
} from 'components/annotation-page/canvas/views/canvas3d/canvas-wrapper3D';
import ContextImage from 'components/annotation-page/canvas/views/context-image/context-image';
import ContextImage3D from 'components/annotation-page/canvas/views/context-image/context-image-3d';
import CVATTooltip from 'components/common/cvat-tooltip';
import { REVEAL_PERSPECTIVE_EVENT } from 'utils/annotation';
import { subKeyMap } from 'utils/component-subkeymap';
import { ShortcutScope } from 'utils/enums';
import { useUpdateEffect } from 'utils/hooks';
import GlobalHotKeys from 'utils/mousetrap-react';
import { shallowEqual } from 'utils/redux';
import defaultLayout, { ItemLayout, ViewType } from './canvas-layout.conf';

const ReactGridLayout = WidthProvider(RGL);

const componentShortcuts = {
    TOGGLE_FULL_VIEW: {
        name: 'Toggle full view',
        description: 'Expand the hovered view or restore the grid view',
        sequences: ['shift+v'],
        scope: ShortcutScope.ANNOTATION_PAGE,
    },
};

registerComponentShortcuts(componentShortcuts);

const ViewFabric = (
    itemLayout: ItemLayout, dimension: DimensionType, onObjectFocused?: () => void,
): JSX.Element => {
    const { viewType: type, offset } = itemLayout;

    let component = null;
    switch (type) {
        case ViewType.CANVAS:
            component = <CanvasWrapperComponent />;
            break;
        case ViewType.CANVAS_3D:
            component = <PerspectiveViewComponent />;
            break;
        case ViewType.RELATED_IMAGE:
            component = dimension === DimensionType.DIMENSION_3D ?
                <ContextImage3D offset={offset} onObjectFocused={onObjectFocused} /> : <ContextImage offset={offset} />;
            break;
        case ViewType.CANVAS_3D_FRONT:
            component = <FrontViewComponent />;
            break;
        case ViewType.CANVAS_3D_SIDE:
            component = <SideViewComponent />;
            break;
        case ViewType.CANVAS_3D_TOP:
            component = <TopViewComponent />;
            break;
        default:
            component = <div> Undefined view </div>;
    }

    return component;
};

const fitLayout = (type: DimensionType, layoutConfig: ItemLayout[]): ItemLayout[] => {
    const updatedLayout: ItemLayout[] = [];

    const relatedViews = layoutConfig
        .filter((item: ItemLayout) => item.viewType === ViewType.RELATED_IMAGE);
    const relatedViewsCols = relatedViews.length > 6 ? 2 : 1;
    let height = Math.floor(config.CANVAS_WORKSPACE_ROWS / (relatedViews.length / relatedViewsCols));
    height = Math.min(height, config.CANVAS_WORKSPACE_DEFAULT_CONTEXT_HEIGHT);
    relatedViews.forEach((view: ItemLayout, i: number) => {
        updatedLayout.push({
            ...view,
            h: height,
            w: relatedViews.length > 6 ? 2 : 3,
            x: relatedViewsCols === 1 ? 9 : 8 + (i % 2) * 2,
            y: height * i,
        });
    });

    let widthAvail = config.CANVAS_WORKSPACE_COLS;
    if (updatedLayout.length > 0) {
        widthAvail -= updatedLayout[0].w * relatedViewsCols;
    }

    if (type === DimensionType.DIMENSION_2D) {
        const canvas = layoutConfig
            .find((item: ItemLayout) => item.viewType === ViewType.CANVAS) as ItemLayout;
        updatedLayout.push({
            ...canvas,
            x: 0,
            y: 0,
            w: widthAvail,
            h: config.CANVAS_WORKSPACE_ROWS,
        });
    } else {
        const canvas = layoutConfig
            .find((item: ItemLayout) => item.viewType === ViewType.CANVAS_3D) as ItemLayout;
        const top = layoutConfig
            .find((item: ItemLayout) => item.viewType === ViewType.CANVAS_3D_TOP) as ItemLayout;
        const side = layoutConfig
            .find((item: ItemLayout) => item.viewType === ViewType.CANVAS_3D_SIDE) as ItemLayout;
        const front = layoutConfig
            .find((item: ItemLayout) => item.viewType === ViewType.CANVAS_3D_FRONT) as ItemLayout;
        const helpfulCanvasViewHeight = 3;
        updatedLayout.push({
            ...canvas,
            x: 0,
            y: 0,
            w: widthAvail,
            h: config.CANVAS_WORKSPACE_ROWS - helpfulCanvasViewHeight,
        }, {
            ...top,
            x: 0,
            y: config.CANVAS_WORKSPACE_ROWS,
            w: Math.ceil(widthAvail / 3),
            h: helpfulCanvasViewHeight,
        }, {
            ...side,
            x: Math.ceil(widthAvail / 3),
            y: config.CANVAS_WORKSPACE_ROWS,
            w: Math.ceil(widthAvail / 3),
            h: helpfulCanvasViewHeight,
        }, {
            ...front,
            x: Math.ceil(widthAvail / 3) * 2,
            y: config.CANVAS_WORKSPACE_ROWS,
            w: Math.floor(widthAvail / 3),
            h: helpfulCanvasViewHeight,
        });
    }

    return updatedLayout;
};

function CanvasLayout({ type }: { type?: DimensionType }): JSX.Element {
    const {
        relatedFiles,
        canvasInstance,
        canvasBackgroundColor,
        keyMap,
        normalizedKeyMap,
    } = useSelector((state: CombinedState) => ({
        relatedFiles: state.annotation.player.frame.relatedFiles,
        canvasInstance: state.annotation.canvas.instance,
        canvasBackgroundColor: state.settings.player.canvasBackgroundColor,
        keyMap: state.shortcuts.keyMap,
        normalizedKeyMap: state.shortcuts.normalizedKeyMap,
    }), shallowEqual);

    const computeRowHeight = (): number => {
        const container = window.document.getElementsByClassName('cvat-annotation-header')[0];
        let containerHeight = window.innerHeight;
        if (container) {
            containerHeight = window.innerHeight - container.getBoundingClientRect().bottom;
            // https://github.com/react-grid-layout/react-grid-layout/issues/628#issuecomment-1228453084
            return Math.floor(
                (containerHeight - config.CANVAS_WORKSPACE_MARGIN * (config.CANVAS_WORKSPACE_ROWS)) /
                config.CANVAS_WORKSPACE_ROWS,
            );
        }

        return 0;
    };

    const getLayout = useCallback(() => (
        defaultLayout[(type as DimensionType).toUpperCase() as '2D' | '3D'][Math.min(relatedFiles, 3)]
    ), [type, relatedFiles]);

    const [layoutConfig, setLayoutConfig] = useState<ItemLayout[]>(getLayout());
    const [rowHeight, setRowHeight] = useState<number>(Math.floor(computeRowHeight()));
    const [fullscreenKey, setFullscreenKey] = useState<string>('');
    const hoveredViewKey = useRef<string>('');

    const fitCanvas = useCallback(() => {
        if (canvasInstance instanceof Canvas) {
            // only applicable for 2D canvas because of SVG-based nature
            canvasInstance.fitCanvas();
            canvasInstance.fit();
        }
    }, [canvasInstance]);

    useEffect(() => {
        const onResize = (): void => {
            setRowHeight(computeRowHeight());
            fitCanvas();
            const [el] = window.document.getElementsByClassName('cvat-canvas-grid-root');
            if (el) {
                el.addEventListener('transitionend', () => {
                    fitCanvas();
                }, { once: true });
            }
        };

        window.addEventListener('resize', onResize);
        return () => {
            window.removeEventListener('resize', onResize);
        };
    }, [fitCanvas]);

    useEffect(() => {
        setRowHeight(computeRowHeight());
    }, []);

    useUpdateEffect(() => {
        window.dispatchEvent(new Event('resize'));
    }, [layoutConfig]);

    const layout = layoutConfig.map((value: ItemLayout) => ({
        x: value.x,
        y: value.y,
        w: value.w,
        h: value.h,
        i: typeof (value.viewIndex) !== 'undefined' ? `${value.viewType}_${value.viewIndex}` : `${value.viewType}`,
    }));

    const setFullView = useCallback((key: string): void => {
        setFullscreenKey(key);
        window.dispatchEvent(new Event('resize'));
    }, []);
    const restoreGridView = useCallback((): void => setFullView(''), [setFullView]);

    useEffect(() => {
        if (!(canvasInstance instanceof Canvas3d) || !fullscreenKey || fullscreenKey === ViewType.CANVAS_3D) {
            return undefined;
        }

        const { perspective } = canvasInstance.html();
        perspective.addEventListener(REVEAL_PERSPECTIVE_EVENT, restoreGridView);
        return () => perspective.removeEventListener(REVEAL_PERSPECTIVE_EVENT, restoreGridView);
    }, [canvasInstance, fullscreenKey, restoreGridView]);

    const children = layoutConfig.map((value, index) => ViewFabric(
        value, type as DimensionType, fullscreenKey === layout[index].i ? restoreGridView : undefined,
    ));

    const handlers = {
        TOGGLE_FULL_VIEW: (): boolean => {
            if (!fullscreenKey && !layout.some((item) => item.i === hoveredViewKey.current)) {
                return true;
            }

            setFullView(fullscreenKey ? '' : hoveredViewKey.current);
            return false;
        },
    };

    const singleClassName = 'cvat-canvas-grid-root-single';
    const className = !relatedFiles && children.length <= 1 ?
        `cvat-canvas-grid-root ${singleClassName}` : 'cvat-canvas-grid-root';
    const showCommonSetups = Boolean(relatedFiles) || children.length > 1;
    const commonSetups = (
        <div className='cvat-grid-layout-common-setups'>
            <CVATTooltip title='Fit views'>
                <PicCenterOutlined
                    onClick={() => {
                        setLayoutConfig(fitLayout(type as DimensionType, layoutConfig));
                        window.dispatchEvent(new Event('resize'));
                    }}
                />
            </CVATTooltip>
            <CVATTooltip title='Add context image'>
                <PlusOutlined
                    style={{
                        pointerEvents: !relatedFiles ? 'none' : undefined,
                        opacity: !relatedFiles ? 0.2 : undefined,
                    }}
                    disabled={!!relatedFiles}
                    onClick={() => {
                        const MAXIMUM_RELATED = 12;
                        const existingRelated = layoutConfig
                            .filter((configItem: ItemLayout) => configItem.viewType === ViewType.RELATED_IMAGE);

                        if (existingRelated.length >= MAXIMUM_RELATED) {
                            return;
                        }

                        if (existingRelated.length === 0) {
                            setLayoutConfig(defaultLayout[type?.toUpperCase() as '2D' | '3D']['1']);
                            return;
                        }

                        const viewIndexes = existingRelated
                            .map((item: ItemLayout) => +(item.viewIndex as string)).sort();
                        const max = Math.max(...viewIndexes);
                        let viewIndex = max + 1;
                        for (let i = 0; i < max + 1; i++) {
                            if (!viewIndexes.includes(i)) {
                                viewIndex = i;
                                break;
                            }
                        }

                        const latest = existingRelated[existingRelated.length - 1];
                        const copy = { ...latest, offset: [0, viewIndex], viewIndex: `${viewIndex}` };
                        setLayoutConfig(fitLayout(type as DimensionType, [...layoutConfig, copy]));
                        window.dispatchEvent(new Event('resize'));
                    }}
                />
            </CVATTooltip>
            <CVATTooltip title='Reload layout'>
                <ReloadOutlined onClick={() => {
                    setLayoutConfig([...getLayout()]);
                    window.dispatchEvent(new Event('resize'));
                }}
                />
            </CVATTooltip>
        </div>
    );

    return (
        <Layout.Content>
            <GlobalHotKeys keyMap={subKeyMap(componentShortcuts, keyMap)} handlers={handlers} />
            { !!rowHeight && (
                <ReactGridLayout
                    cols={config.CANVAS_WORKSPACE_COLS}
                    maxRows={config.CANVAS_WORKSPACE_ROWS}
                    style={{ background: canvasBackgroundColor }}
                    containerPadding={[config.CANVAS_WORKSPACE_PADDING, config.CANVAS_WORKSPACE_PADDING]}
                    margin={[config.CANVAS_WORKSPACE_MARGIN, config.CANVAS_WORKSPACE_MARGIN]}
                    className={className}
                    rowHeight={rowHeight}
                    layout={layout}
                    onLayoutChange={(updatedLayout: RGL.Layout[]) => {
                        const transformedLayout = layoutConfig.map((itemLayout: ItemLayout, i: number): ItemLayout => ({
                            ...itemLayout,
                            x: updatedLayout[i].x,
                            y: updatedLayout[i].y,
                            w: updatedLayout[i].w,
                            h: updatedLayout[i].h,
                        }));

                        if (!isEqual(layoutConfig, transformedLayout)) {
                            setLayoutConfig(transformedLayout);
                        }
                    }}
                    resizeHandle={((_: unknown, ref: React.MutableRefObject<HTMLDivElement>) => (
                        <div ref={ref} className='cvat-grid-item-resize-handler react-resizable-handle' />
                    )) as any}
                    draggableHandle='.cvat-grid-item-drag-handler'
                >
                    { children.map((child: JSX.Element, idx: number): JSX.Element => {
                        const { viewType, viewIndex } = layoutConfig[idx];
                        const key = typeof viewIndex !== 'undefined' ? `${viewType}_${viewIndex}` : `${viewType}`;
                        return (
                            <div
                                style={fullscreenKey === key ? { backgroundColor: canvasBackgroundColor } : {}}
                                className={fullscreenKey === key ?
                                    'cvat-canvas-grid-item cvat-canvas-grid-fullscreen-item' :
                                    'cvat-canvas-grid-item'}
                                key={key}
                                onMouseEnter={() => {
                                    hoveredViewKey.current = key;
                                }}
                                onMouseLeave={() => {
                                    hoveredViewKey.current = '';
                                }}
                            >
                                <DragOutlined className='cvat-grid-item-drag-handler' />
                                { viewType === ViewType.RELATED_IMAGE && (
                                    <CloseOutlined
                                        className='cvat-grid-item-close-button'
                                        onClick={() => {
                                            if (fullscreenKey === key) {
                                                setFullView('');
                                            }

                                            setLayoutConfig(
                                                layoutConfig
                                                    .filter((item: ItemLayout) => !(
                                                        item.viewType === viewType && item.viewIndex === viewIndex
                                                    )),
                                            );
                                        }}
                                    />
                                )}
                                {fullscreenKey === key ? (
                                    <CVATTooltip title={`Restore grid view ${normalizedKeyMap.TOGGLE_FULL_VIEW}`}>
                                        <FullscreenExitOutlined
                                            className='cvat-grid-item-fullscreen-handler'
                                            onClick={restoreGridView}
                                        />
                                    </CVATTooltip>
                                ) : (
                                    <CVATTooltip title={`Expand view ${normalizedKeyMap.TOGGLE_FULL_VIEW}`}>
                                        <FullscreenOutlined
                                            className='cvat-grid-item-fullscreen-handler'
                                            onClick={() => setFullView(key)}
                                        />
                                    </CVATTooltip>
                                )}

                                { child }
                                {showCommonSetups && (
                                    viewType === ViewType.CANVAS || viewType === ViewType.CANVAS_3D
                                ) && commonSetups}
                            </div>
                        );
                    }) }
                </ReactGridLayout>
            )}
            { type === DimensionType.DIMENSION_3D && <CanvasWrapper3DComponent /> }
        </Layout.Content>
    );
}

CanvasLayout.defaultProps = {
    type: DimensionType.DIMENSION_2D,
};

CanvasLayout.PropType = {
    type: PropTypes.oneOf(Object.values(DimensionType)),
};

export default React.memo(CanvasLayout);
