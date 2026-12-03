// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useRef, useEffect, useState } from 'react';
import ReactDOM from 'react-dom';
import PropTypes from 'prop-types';
import Text from 'antd/lib/typography/Text';
import Spin from 'antd/lib/spin';
import { CloseOutlined } from '@ant-design/icons';

interface Props {
    names: string[];
    getImage: (name: string) => Promise<ImageBitmap>;
    offset: number;
    onChangeOffset: (offset: number) => void;
    onClose: () => void;
}

function CanvasWithRef({
    getImage, isActive, onClick, name,
}: {
    getImage: (name: string) => Promise<ImageBitmap>;
    name: string;
    isActive: boolean;
    onClick: () => void;
}): JSX.Element {
    const ref = useRef<HTMLCanvasElement>(null);
    const [failed, setFailed] = useState(false);
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        let unmounted = false;
        setLoading(true);
        setFailed(false);
        if (ref.current) {
            ref.current.getContext('2d')?.clearRect(0, 0, ref.current.width, ref.current.height);
        }
        getImage(name).then((image) => {
            if (!unmounted && ref.current) {
                const context = ref.current.getContext('2d');
                if (context) {
                    ref.current.width = image.width;
                    ref.current.height = image.height;
                    context.drawImage(image, 0, 0);
                }
            }
        }).catch(() => {
            if (!unmounted) {
                setFailed(true);
            }
        }).finally(() => {
            if (!unmounted) {
                setLoading(false);
            }
        });
        return () => {
            unmounted = true;
        };
    }, [getImage, name]);

    return (
        <div className={(isActive ? ['cvat-context-image-gallery-item cvat-context-image-gallery-item-current'] : ['cvat-context-image-gallery-item']).join(' ')}>
            <Text strong className='cvat-context-image-gallery-item-name'>{name}</Text>
            {loading && <Spin size='small' />}
            {failed && <Text>No data</Text>}
            <canvas
                ref={ref}
                onClick={onClick}
            />
        </div>
    );
}

function ContextImageSelector(props: Props): React.ReactPortal {
    const {
        names, getImage, offset, onChangeOffset, onClose,
    } = props;

    return ReactDOM.createPortal((
        <div className='cvat-context-image-overlay'>
            <div className='cvat-context-image-gallery'>
                <div className='cvat-context-image-gallery-header'>
                    <Text>
                        Click the image to display it as a context image
                    </Text>
                    <CloseOutlined className='cvat-context-image-close-button' onClick={onClose} />
                </div>
                <div className='cvat-context-image-gallery-items'>
                    { names.map((key, i: number) => (
                        <CanvasWithRef
                            name={key}
                            getImage={getImage}
                            isActive={offset === i}
                            onClick={() => {
                                onChangeOffset(i);
                                onClose();
                            }}
                            key={key}
                        />
                    ))}
                </div>
            </div>
        </div>
    ), window.document.body);
}

ContextImageSelector.PropType = {
    names: PropTypes.arrayOf(PropTypes.string),
    offset: PropTypes.number,
    onChangeOffset: PropTypes.func,
    onClose: PropTypes.func,
};

export default React.memo(ContextImageSelector);
