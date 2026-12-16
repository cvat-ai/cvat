// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import './styles.scss';
import React, {
    useEffect,
    useRef,
    useState,
} from 'react';
import { useSelector } from 'react-redux';

import PropTypes from 'prop-types';
import notification from 'antd/lib/notification';
import Spin from 'antd/lib/spin';
import Text from 'antd/lib/typography/Text';
import { SettingOutlined } from '@ant-design/icons';

import { shallowEqual } from 'utils/redux';
import type { Size } from 'utils/geometry';
import CVATTooltop from 'components/common/cvat-tooltip';
import { CombinedState } from 'reducers';
import ContextImageSelector from './context-image-selector';
import useContextImageViewport from './hooks/use-context-image-viewport';

export interface ContextImageOverlayProps {
    imageSize: Size;
    contextImageName: string;
    scale: number;
    onObjectFocused?(): void;
}

interface Props {
    offset: number[];
    Overlay?: React.ComponentType<ContextImageOverlayProps>;
    overlayProps?: Pick<ContextImageOverlayProps, 'onObjectFocused'>;
    onClick?(): void;
}

function ContextImage(props: Props): JSX.Element {
    const {
        offset, Overlay, overlayProps, onClick,
    } = props;
    const defaultFrameOffset = (offset[0] || 0);
    const defaultContextImageOffset = (offset[1] || 0);

    const [viewportElement, setViewportElement] = useState<HTMLDivElement | null>(null);
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const {
        job,
        frame,
        relatedFiles,
    } = useSelector((state: CombinedState) => ({
        job: state.annotation.job.instance!,
        frame: state.annotation.player.frame.number,
        relatedFiles: state.annotation.player.frame.relatedFiles,
    }), shallowEqual);

    // context image base
    const frameIndex = frame + defaultFrameOffset;

    const [contextImageData, setContextImageData] = useState<Record<string, ImageBitmap>>({});
    const [fetching, setFetching] = useState<boolean>(false);
    const [contextImageOffset, setContextImageOffset] = useState<number>(
        Math.min(defaultContextImageOffset, relatedFiles),
    );

    const [hasError, setHasError] = useState<boolean>(false);
    const [showSelector, setShowSelector] = useState<boolean>(false);

    useEffect(() => {
        let unmounted = false;
        const promise = job.frames.contextImage(frameIndex);
        setFetching(true);
        promise.then((imageBitmaps: Record<string, ImageBitmap>) => {
            if (!unmounted) {
                setContextImageData(imageBitmaps);
            }
        }).catch((error: any) => {
            if (!unmounted) {
                setHasError(true);
                notification.error({
                    message: `Could not fetch context images. Frame: ${frameIndex}`,
                    description: error.toString(),
                });
            }
        }).finally(() => {
            if (!unmounted) {
                setFetching(false);
            }
        });

        return () => {
            setContextImageData({});
            unmounted = true;
        };
    }, [frameIndex]);

    useEffect(() => {
        if (canvasRef.current) {
            const sortedKeys = Object.keys(contextImageData).sort();
            const key = sortedKeys[contextImageOffset];
            const image = contextImageData[key];
            const context = canvasRef.current.getContext('2d');
            if (context && image) {
                canvasRef.current.width = image.width;
                canvasRef.current.height = image.height;
                context.drawImage(image, 0, 0);
            }
        }
    }, [contextImageData, contextImageOffset, canvasRef]);

    const contextImageName = Object.keys(contextImageData).sort()[contextImageOffset];
    const contextImage = contextImageData[contextImageName];

    // feature hooks
    const {
        viewport: imageViewport,
        onPointerDown,
        onPointerMove,
        onClickCapture,
        onDoubleClick,
    } = useContextImageViewport({
        imageSize: contextImage,
        viewportElement,
    });

    // render
    const imagePlaneTransform = imageViewport ?
        `translate(${imageViewport.left}px, ${imageViewport.top}px) ` +
        `scale(${imageViewport.scale})` :
        undefined;

    return (
        <div className='cvat-context-image-wrapper'>
            <div className='cvat-context-image-header'>
                { relatedFiles > 1 && (
                    <SettingOutlined
                        className='cvat-context-image-setup-button'
                        onClick={() => {
                            setShowSelector(true);
                        }}
                    />
                )}
                <div className='cvat-context-image-title'>
                    <CVATTooltop title={contextImageName}>
                        <Text>{contextImageName}</Text>
                    </CVATTooltop>
                </div>
            </div>
            { (hasError ||
                (!fetching && contextImageOffset >= Object.keys(contextImageData).length)) && <Text> No data </Text>}
            { fetching && <Spin size='small' /> }
            {
                contextImageOffset < Object.keys(contextImageData).length &&
                /* eslint-disable jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions */
                <div
                    ref={setViewportElement}
                    className='cvat-context-image-viewport'
                    onPointerDown={onPointerDown}
                    onPointerMove={onPointerMove}
                    onClickCapture={onClickCapture}
                    onDoubleClick={onDoubleClick}
                    onClick={onClick}
                >
                    <div
                        className='cvat-context-image-image-plane'
                        style={{
                            width: contextImage.width,
                            height: contextImage.height,
                            transform: imagePlaneTransform,
                            visibility: imageViewport ? undefined : 'hidden',
                        }}
                    >
                        <canvas ref={canvasRef} className='cvat-context-image-canvas' />
                        {imageViewport && Overlay && contextImage && contextImageName ? (
                            <Overlay
                                {...overlayProps}
                                imageSize={contextImage}
                                contextImageName={contextImageName}
                                scale={imageViewport.scale}
                            />
                        ) : null}
                    </div>
                </div>
                /* eslint-enable jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions */
            }
            { showSelector && (
                <ContextImageSelector
                    images={contextImageData}
                    offset={contextImageOffset}
                    onChangeOffset={(newContextImageOffset: number) => {
                        setContextImageOffset(newContextImageOffset);
                    }}
                    onClose={() => {
                        setShowSelector(false);
                    }}
                />
            )}
        </div>
    );
}

ContextImage.PropType = {
    offset: PropTypes.arrayOf(PropTypes.number),
};

export default React.memo(ContextImage);
