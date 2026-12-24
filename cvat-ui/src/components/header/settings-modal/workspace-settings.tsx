// Copyright (C) 2020-2022 Intel Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';

import { Row, Col } from 'antd/lib/grid';
import Checkbox, { CheckboxChangeEvent } from 'antd/lib/checkbox';
import InputNumber from 'antd/lib/input-number';
import Text from 'antd/lib/typography/Text';
import Slider from 'antd/lib/slider';
import Select from 'antd/lib/select';
import Tag from 'antd/lib/tag';
import Button from 'antd/lib/button';
import Badge from 'antd/lib/badge';
import Icon from '@ant-design/icons';

import { DimensionType } from 'cvat-core-wrapper';
import { RoiSettings } from 'cvat-canvas3d-wrapper';
import { ColorizeIcon } from 'icons';
import ColorPicker from 'components/annotation-page/standard-workspace/objects-side-bar/color-picker';
import {
    MAX_ACCURACY,
} from 'components/annotation-page/standard-workspace/controls-side-bar/approximation-accuracy';
import CVATTooltip from 'components/common/cvat-tooltip';
import { clamp } from 'utils/math';

interface Props {
    roi: RoiSettings;
    onChangeRoi(roi: RoiSettings): void;
    autoSave: boolean;
    autoSaveInterval: number;
    focusedObjectPadding: number;
    showAllInterpolationTracks: boolean;
    showObjectsTextAlways: boolean;
    adaptiveZoom: boolean;
    intelligentPolygonCrop: boolean;
    defaultApproxPolyAccuracy: number;
    textFontSize: number;
    controlPointsSize: number;
    pointCloudSizeScale: number;
    textPosition: 'center' | 'auto';
    textContent: string;
    showConflictRequirements: boolean;
    showTagsOnFrame: boolean;
    onSwitchAutoSave(enabled: boolean): void;
    onChangeAutoSaveInterval(interval: number): void;
    onChangeFocusedObjectPadding(padding: number): void;
    onChangeDefaultApproxPolyAccuracy(approxPolyAccuracy: number): void;
    onSwitchShowingInterpolatedTracks(enabled: boolean): void;
    onSwitchShowingObjectsTextAlways(enabled: boolean): void;
    onSwitchAdaptiveZoom(enabled: boolean): void;
    onSwitchIntelligentPolygonCrop(enabled: boolean): void;
    onChangeTextFontSize(fontSize: number): void;
    onChangeControlPointsSize(pointsSize: number): void;
    onChangePointCloudSizeScale(pointCloudSizeScale: number): void;
    onChangeTextPosition(position: 'auto' | 'center'): void;
    onChangeTextContent(textContent: string[]): void;
    onSwitchShowingConflictRequirements(enabled: boolean): void;
    onSwitchShowingTagsOnFrame(enabled: boolean): void;
}

function DimensionTags({ dimensions }: { dimensions: DimensionType[] }): JSX.Element {
    return (
        <CVATTooltip title={`Applies to ${dimensions.join(', ').toUpperCase()} workspaces`}>
            <span className='cvat-workspace-settings-dimensions'>
                {dimensions.map((dimension) => <Tag key={dimension}>{dimension.toUpperCase()}</Tag>)}
            </span>
        </CVATTooltip>
    );
}

function WorkspaceSettingsComponent(props: Props): JSX.Element {
    const {
        roi,
        autoSave,
        autoSaveInterval,
        focusedObjectPadding,
        showAllInterpolationTracks,
        showObjectsTextAlways,
        adaptiveZoom,
        intelligentPolygonCrop,
        defaultApproxPolyAccuracy,
        textFontSize,
        controlPointsSize,
        pointCloudSizeScale,
        textPosition,
        textContent,
        showConflictRequirements,
        showTagsOnFrame,
        onSwitchAutoSave,
        onChangeAutoSaveInterval,
        onChangeFocusedObjectPadding,
        onSwitchShowingInterpolatedTracks,
        onSwitchShowingObjectsTextAlways,
        onSwitchAdaptiveZoom,
        onSwitchIntelligentPolygonCrop,
        onChangeDefaultApproxPolyAccuracy,
        onChangeTextFontSize,
        onChangeControlPointsSize,
        onChangePointCloudSizeScale,
        onChangeTextPosition,
        onChangeTextContent,
        onSwitchShowingConflictRequirements,
        onSwitchShowingTagsOnFrame,
        onChangeRoi,
    } = props;

    const minAutoSaveInterval = 1;
    const maxAutoSaveInterval = 60;
    const minFocusedObjectPadding = 0;
    const maxFocusedObjectPadding = 1000;
    const minControlPointsSize = 2;
    const maxControlPointsSize = 10;
    const minRoiRadius = 1;
    const maxRoiRadius = 1000;
    const minRoiThickness = 1;
    const maxRoiThickness = 5;

    return (
        <div className='cvat-workspace-settings'>
            <Row className='cvat-player-setting'>
                <Col span={24}>
                    <Checkbox
                        className='cvat-text-color cvat-workspace-settings-auto-save'
                        checked={autoSave}
                        onChange={(event: CheckboxChangeEvent): void => {
                            onSwitchAutoSave(event.target.checked);
                        }}
                    >
                        Enable auto save
                    </Checkbox>
                </Col>
                <Col className='cvat-workspace-settings-auto-save-interval'>
                    <Text type='secondary'> Auto save every </Text>
                    <InputNumber
                        size='small'
                        min={minAutoSaveInterval}
                        max={maxAutoSaveInterval}
                        step={1}
                        value={Math.round(autoSaveInterval / (60 * 1000))}
                        onChange={(value: number | undefined | string): void => {
                            if (typeof value !== 'undefined') {
                                onChangeAutoSaveInterval(
                                    Math.floor(clamp(+value, minAutoSaveInterval, maxAutoSaveInterval)) * 60 * 1000,
                                );
                            }
                        }}
                    />
                    <Text type='secondary'> minutes </Text>
                </Col>
            </Row>
            <Row className='cvat-player-setting'>
                <Col span={24} className='cvat-workspace-settings-show-interpolated'>
                    <Row>
                        <Checkbox
                            className='cvat-text-color'
                            checked={showAllInterpolationTracks}
                            onChange={(event: CheckboxChangeEvent): void => {
                                onSwitchShowingInterpolatedTracks(event.target.checked);
                            }}
                        >
                            Show all interpolation tracks
                        </Checkbox>
                    </Row>
                    <Row>
                        <Text type='secondary'> Show hidden interpolated objects in the side panel</Text>
                    </Row>
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_2D, DimensionType.DIMENSION_3D]} />
            </Row>
            <Row className='cvat-workspace-settings-show-text-always cvat-player-setting'>
                <Col span={24}>
                    <Checkbox
                        className='cvat-text-color'
                        checked={showObjectsTextAlways}
                        onChange={(event: CheckboxChangeEvent): void => {
                            onSwitchShowingObjectsTextAlways(event.target.checked);
                        }}
                    >
                        Always show object details
                    </Checkbox>
                </Col>
                <Col span={24}>
                    <Text type='secondary'>
                        Show text for an object on the canvas not only when the object is activated
                    </Text>
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_2D]} />
            </Row>
            <Row className='cvat-workspace-settings-text-heading'>
                <Col span={24}>
                    <Text strong>Object text</Text>
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_2D]} />
            </Row>
            <Row className='cvat-workspace-settings-text-settings cvat-player-setting'>
                <Col span={24}>
                    <Text>Content of a text</Text>
                </Col>
                <Col span={16}>
                    <Select
                        className='cvat-workspace-settings-text-content'
                        mode='multiple'
                        value={textContent.split(',').filter((entry: string) => !!entry)}
                        onChange={onChangeTextContent}
                    >
                        <Select.Option value='id'>ID</Select.Option>
                        <Select.Option value='label'>Label</Select.Option>
                        <Select.Option value='attributes'>Attributes</Select.Option>
                        <Select.Option value='source'>Source</Select.Option>
                        <Select.Option value='descriptions'>Descriptions</Select.Option>
                        <Select.Option value='dimensions'>Dimensions</Select.Option>
                        <Select.Option value='layer'>Layer</Select.Option>
                    </Select>
                </Col>
            </Row>
            <Row className='cvat-workspace-settings-text-settings cvat-player-setting'>
                <Col span={12}>
                    <Text>Position of a text</Text>
                </Col>
                <Col span={12}>
                    <Text>Font size of a text</Text>
                </Col>
                <Col span={12}>
                    <Select
                        className='cvat-workspace-settings-text-position'
                        value={textPosition}
                        onChange={onChangeTextPosition}
                    >
                        <Select.Option value='auto'>Auto</Select.Option>
                        <Select.Option value='center'>Center</Select.Option>
                    </Select>
                </Col>
                <Col span={12}>
                    <InputNumber
                        className='cvat-workspace-settings-text-size'
                        onChange={onChangeTextFontSize}
                        min={8}
                        max={20}
                        value={textFontSize}
                    />
                </Col>
            </Row>
            <Row className='cvat-workspace-settings-show-conflict-requirements cvat-player-setting'>
                <Col span={24}>
                    <Checkbox
                        className='cvat-text-color'
                        checked={showConflictRequirements}
                        onChange={(event: CheckboxChangeEvent): void => {
                            onSwitchShowingConflictRequirements(event.target.checked);
                        }}
                    >
                        Show requirements in conflict tooltips
                    </Checkbox>
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_2D]} />
            </Row>
            <Row className='cvat-workspace-settings-adaptive-zoom cvat-player-setting'>
                <Col span={24}>
                    <Checkbox
                        className='cvat-text-color'
                        checked={adaptiveZoom}
                        onChange={(event: CheckboxChangeEvent): void => {
                            onSwitchAdaptiveZoom(event.target.checked);
                        }}
                    >
                        Adaptive zoom algorithm
                    </Checkbox>
                </Col>
                <Col span={24}>
                    <Text type='secondary'>
                        Enable smoother version of zooming, compatible with a trackpad and pinch gestures
                    </Text>
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_2D]} />
            </Row>
            <Row className='cvat-workspace-settings-intelligent-polygon-cropping cvat-player-setting'>
                <Col span={24}>
                    <Checkbox
                        className='cvat-text-color'
                        checked={intelligentPolygonCrop}
                        onChange={(event: CheckboxChangeEvent): void => {
                            onSwitchIntelligentPolygonCrop(event.target.checked);
                        }}
                    >
                        Intelligent polygon cropping
                    </Checkbox>
                </Col>
                <Col span={24}>
                    <Text type='secondary'>Try to crop polygons automatically when editing</Text>
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_2D]} />
            </Row>
            <Row className='cvat-workspace-settings-show-frame-tags cvat-player-setting'>
                <Col span={24}>
                    <Checkbox
                        className='cvat-text-color'
                        checked={showTagsOnFrame}
                        onChange={(event: CheckboxChangeEvent): void => {
                            onSwitchShowingTagsOnFrame(event.target.checked);
                        }}
                    >
                        Show tags on frame
                    </Checkbox>
                </Col>
                <Col span={24}>
                    <Text type='secondary'>Show frame tags in the corner of the workspace</Text>
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_2D]} />
            </Row>
            <Row className='cvat-workspace-settings-focused-object-padding cvat-player-setting'>
                <Col>
                    <Text className='cvat-text-color'> Focused object padding </Text>
                    <InputNumber
                        min={minFocusedObjectPadding}
                        max={maxFocusedObjectPadding}
                        value={focusedObjectPadding}
                        onChange={(value: number | null): void => {
                            if (typeof value === 'number') {
                                onChangeFocusedObjectPadding(
                                    Math.floor(clamp(+value, minFocusedObjectPadding, maxFocusedObjectPadding)),
                                );
                            }
                        }}
                    />
                </Col>
                <Col span={24}>
                    <Text type='secondary'>Adds extra space in pixels around an object when it gets fitted</Text>
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_2D, DimensionType.DIMENSION_3D]} />
            </Row>
            <Row className='cvat-workspace-settings-control-points-size cvat-player-setting'>
                <Col>
                    <Text className='cvat-text-color'> Control points size </Text>
                    <InputNumber
                        min={minControlPointsSize}
                        max={maxControlPointsSize}
                        value={controlPointsSize}
                        onChange={(value: number | undefined | string): void => {
                            if (typeof value !== 'undefined') {
                                onChangeControlPointsSize(
                                    Math.floor(clamp(+value, minControlPointsSize, maxControlPointsSize)),
                                );
                            }
                        }}
                    />
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_2D, DimensionType.DIMENSION_3D]} />
            </Row>
            <Row className='cvat-workspace-settings-point-cloud-size cvat-player-setting'>
                <Col>
                    <Text className='cvat-text-color'>Point cloud size</Text>
                </Col>
                <Col span={9} offset={1}>
                    <Slider
                        min={0.8}
                        max={1.2}
                        step={0.1}
                        value={pointCloudSizeScale}
                        dots
                        tooltip={{ formatter: (value): string => `${Math.round(value * 100)}%` }}
                        onChange={onChangePointCloudSizeScale}
                    />
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_3D]} />
            </Row>
            <Row className='cvat-player-setting'>
                <Col span={24}>
                    <Checkbox
                        checked={roi.enabled}
                        onChange={(event: CheckboxChangeEvent): void => {
                            onChangeRoi({ ...roi, enabled: event.target.checked });
                        }}
                    >
                        Show region of interest
                    </Checkbox>
                </Col>
                <Col span={24} className='cvat-workspace-settings-roi-controls'>
                    <Text>Radius </Text>
                    <InputNumber
                        size='small'
                        min={minRoiRadius}
                        max={maxRoiRadius}
                        step={1}
                        value={roi.radius}
                        onChange={(value: number | null): void => {
                            if (value !== null) {
                                onChangeRoi({ ...roi, radius: value });
                            }
                        }}
                    />
                    <Text> Thickness </Text>
                    <InputNumber
                        size='small'
                        min={minRoiThickness}
                        max={maxRoiThickness}
                        step={1}
                        precision={0}
                        value={roi.thickness}
                        onChange={(value: number | null): void => {
                            if (value !== null && Number.isInteger(value)) {
                                onChangeRoi({ ...roi, thickness: value });
                            }
                        }}
                    />
                    <ColorPicker
                        value={roi.color}
                        onChange={(color): void => onChangeRoi({ ...roi, color })}
                        resetVisible={false}
                    >
                        <Button size='small' aria-label='Change ROI color'>
                            <Badge color={roi.color} text={<Icon component={ColorizeIcon} />} />
                        </Button>
                    </ColorPicker>
                </Col>
                <Col span={24}>
                    <Text type='secondary'>
                        A ring centered at the origin. Radius is in point cloud units;
                        thickness is in tenths of a unit.
                    </Text>
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_3D]} />
            </Row>
            <Row className='cvat-workspace-settings-approx-poly-threshold cvat-player-setting'>
                <Col>
                    <Text className='cvat-text-color'>Default polygon simplification threshold</Text>
                </Col>
                <Col span={9} offset={1}>
                    <Slider
                        min={0}
                        max={MAX_ACCURACY}
                        step={1}
                        value={defaultApproxPolyAccuracy}
                        dots
                        onChange={onChangeDefaultApproxPolyAccuracy}
                    />
                </Col>
                <Col>
                    <Text type='secondary'>
                        Higher values preserve more polygon detail. Used for serverless interactors,
                        OpenCV scissors, and polygon simplification
                    </Text>
                </Col>
                <DimensionTags dimensions={[DimensionType.DIMENSION_2D]} />
            </Row>
        </div>
    );
}

export default React.memo(WorkspaceSettingsComponent);
