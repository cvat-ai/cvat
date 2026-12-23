// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import './styles.scss';
import React, {
    useCallback,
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

    const [imageNames, setImageNames] = useState<{ frame: number; jobID: number; names: string[] } | null>(null);
    const [decodedImage, setDecodedImage] = useState<{
        frame: number; name: string; jobID: number; image: ImageBitmap;
    } | null>(null);
    const [fetchingNames, setFetchingNames] = useState<boolean>(false);
    const [fetchingImage, setFetchingImage] = useState<boolean>(false);
    const [contextImageOffset, setContextImageOffset] = useState<number>(
        Math.min(defaultContextImageOffset, relatedFiles),
    );

    const [hasError, setHasError] = useState<boolean>(false);
    const [showSelector, setShowSelector] = useState<boolean>(false);
    const namesLoaded = imageNames?.frame === frameIndex && imageNames.jobID === job.id;
    const names = namesLoaded ? imageNames.names : [];
    const contextImageName = names[contextImageOffset];
    const contextImage = decodedImage?.frame === frameIndex && decodedImage.name === contextImageName &&
        decodedImage.jobID === job.id ? decodedImage.image : undefined;
    const getImage = useCallback((name: string): Promise<ImageBitmap> => (
        job.frames.contextImageByName(frameIndex, name)
    ), [job, frameIndex]);

    useEffect(() => {
        let outdated = false;
        setFetchingNames(true);
        setHasError(false);
        job.frames.contextImageNames(frameIndex).then((result: string[]) => {
            if (!outdated) {
                setImageNames({ frame: frameIndex, jobID: job.id, names: result });
            }
        }).catch((error: any) => {
            if (!outdated) {
                setHasError(true);
                notification.error({
                    message: `Could not fetch context images. Frame: ${frameIndex}`,
                    description: error.toString(),
                });
            }
        }).finally(() => {
            if (!outdated) {
                setFetchingNames(false);
            }
        });

        return () => {
            outdated = true;
        };
    }, [frameIndex, job.frames.contextImageNames, job.id]);

    useEffect(() => {
        if (!contextImageName) {
            setFetchingImage(false);
            return undefined;
        }

        let outdated = false;
        setFetchingImage(true);
        setHasError(false);
        getImage(contextImageName).then((image) => {
            if (!outdated) {
                setDecodedImage({
                    frame: frameIndex,
                    name: contextImageName,
                    jobID: job.id,
                    image,
                });
            }
        }).catch((error: unknown) => {
            if (!outdated) {
                setHasError(true);
                notification.error({
                    message: `Could not decode context image. Frame: ${frameIndex}`,
                    description: String(error),
                });
            }
        }).finally(() => {
            if (!outdated) {
                setFetchingImage(false);
            }
        });
        return () => {
            outdated = true;
        };
    }, [contextImageName, frameIndex, getImage, job.id]);

    useEffect(() => {
        if (canvasRef.current) {
            const context = canvasRef.current.getContext('2d');
            if (context && contextImage) {
                canvasRef.current.width = contextImage.width;
                canvasRef.current.height = contextImage.height;
                context.drawImage(contextImage, 0, 0);
            }
        }
    }, [contextImage]);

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
                (namesLoaded && !fetchingNames && contextImageOffset >= names.length)) && <Text> No data </Text>}
            { (fetchingNames || fetchingImage || (!namesLoaded && !hasError)) && <Spin size='small' /> }
            {
                contextImage &&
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
                    names={names}
                    getImage={getImage}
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
