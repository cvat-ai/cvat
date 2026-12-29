# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import io
import math
from logging import Logger
from pathlib import Path
from types import SimpleNamespace as namespace

import cvat_sdk.auto_annotation as cvataa
import PIL.Image
import pytest
from cvat_sdk import Client, models
from cvat_sdk.attributes import attribute_vals_from_dict, number_attribute_values
from cvat_sdk.core.proxies.annotations import AnnotationUpdateAction
from cvat_sdk.core.proxies.tasks import ResourceType

from shared.utils.helpers import generate_image_file

from .util import make_pbar

try:
    import torchvision.models as torchvision_models
except ModuleNotFoundError:
    torchvision_models = None


@pytest.fixture(autouse=True)
def _common_setup(
    tmp_path: Path,
    fxt_login: tuple[Client, str],
    fxt_logger: tuple[Logger, io.StringIO],
    restore_redis_ondisk_per_function,
    restore_redis_inmem_per_function,
):
    logger = fxt_logger[0]
    client = fxt_login[0]
    client.logger = logger
    client.config.cache_dir = tmp_path / "cache"

    api_client = client.api_client
    for k in api_client.configuration.logger:
        api_client.configuration.logger[k] = logger


class TestDetectionFunctionSpec:
    def _test_bad_spec(self, exc_match: str, **kwargs) -> None:
        with pytest.raises(cvataa.BadFunctionError, match=exc_match):
            cvataa.DetectionFunctionSpec(**kwargs)

    def _test_bad_attributes(self, exc_match: str, *attrs: models.AttributeRequest) -> None:
        self._test_bad_spec(
            exc_match, labels=[cvataa.label_spec("car", 123, attributes=list(attrs))]
        )

        self._test_bad_spec(
            exc_match,
            labels=[
                cvataa.skeleton_label_spec(
                    "car", 123, [cvataa.keypoint_spec("engine", 1234, attributes=list(attrs))]
                ),
            ],
        )

    def test_attribute_without_id(self):
        self._test_bad_attributes(
            "attribute .+ has no ID",
            models.AttributeRequest("brand", mutable=False, input_type="text", values=[]),
        )

    def test_duplicate_attribute_id(self):
        self._test_bad_attributes(
            "same ID as another attribute",
            cvataa.text_attribute_spec("brand", 1),
            cvataa.text_attribute_spec("color", 1),
        )

    def test_invalid_attribute_values(self):
        self._test_bad_attributes(
            "has invalid values",
            cvataa.number_attribute_spec("year", 1, []),
        )

    def test_label_without_id(self):
        self._test_bad_spec(
            "label .+ has no ID",
            labels=[
                models.PatchedLabelRequest(
                    name="car",
                ),
            ],
        )

    def test_duplicate_label_id(self):
        self._test_bad_spec(
            "same ID as another label",
            labels=[
                cvataa.label_spec("car", 123),
                cvataa.label_spec("bicycle", 123),
            ],
        )

    def test_non_skeleton_sublabels(self):
        self._test_bad_spec(
            "should be 'skeleton'",
            labels=[
                cvataa.label_spec(
                    "car",
                    123,
                    sublabels=[models.SublabelRequest("wheel", id=1)],
                ),
            ],
        )

    def test_sublabel_without_id(self):
        self._test_bad_spec(
            "sublabel .+ of label .+ has no ID",
            labels=[
                cvataa.skeleton_label_spec(
                    "car",
                    123,
                    [models.SublabelRequest("wheel")],
                ),
            ],
        )

    def test_duplicate_sublabel_id(self):
        self._test_bad_spec(
            "same ID as another sublabel",
            labels=[
                cvataa.skeleton_label_spec(
                    "cat",
                    123,
                    [
                        cvataa.keypoint_spec("head", 1),
                        cvataa.keypoint_spec("tail", 1),
                    ],
                ),
            ],
        )

    def test_sublabel_wrong_type(self):
        self._test_bad_spec(
            "should be 'points'",
            labels=[
                cvataa.skeleton_label_spec(
                    "cat", 123, [models.SublabelRequest(name="head", id=1, type="any")]
                )
            ],
        )


class TestTaskAutoAnnotation:
    @pytest.fixture(autouse=True)
    def setup(
        self,
        tmp_path: Path,
        fxt_login: tuple[Client, str],
    ):
        self.client = fxt_login[0]
        self.images = [
            generate_image_file("1.png", size=(333, 333), color=(0, 0, 0)),
            generate_image_file("2.png", size=(333, 333), color=(100, 100, 100)),
        ]

        image_dir = tmp_path / "images"
        image_dir.mkdir()

        image_paths = []
        for image in self.images:
            image_path = image_dir / image.name
            image_path.write_bytes(image.getbuffer())
            image_paths.append(image_path)

        self.task = self.client.tasks.create_from_data(
            models.TaskWriteRequest(
                "Auto-annotation test task",
                labels=[
                    models.PatchedLabelRequest(name="person"),
                    models.PatchedLabelRequest(name="person-tag", type="tag"),
                    models.PatchedLabelRequest(name="person-rect", type="rectangle"),
                    models.PatchedLabelRequest(name="person-mask", type="mask"),
                    models.PatchedLabelRequest(name="person-poly", type="polygon"),
                    models.PatchedLabelRequest(
                        name="cat",
                        type="skeleton",
                        attributes=[
                            models.AttributeRequest(
                                name="color",
                                mutable=False,
                                input_type="select",
                                values=["gray", "calico"],
                            ),
                        ],
                        sublabels=[
                            models.SublabelRequest(
                                name="head",
                                attributes=[
                                    models.AttributeRequest(
                                        name="size",
                                        mutable=False,
                                        input_type="number",
                                        values=["1", "10", "1"],
                                    ),
                                ],
                            ),
                            models.SublabelRequest(name="tail"),
                        ],
                    ),
                ],
            ),
            resource_type=ResourceType.LOCAL,
            resources=image_paths,
        )

        task_labels = self.task.get_labels()
        self.task_labels_by_id = {label.id: label for label in task_labels}
        self.cat_sublabels_by_id = {
            sl.id: sl
            for sl in next(label for label in task_labels if label.name == "cat").sublabels
        }
        self.cat_attributes_by_id = {
            attr.id: attr
            for attr in next(label for label in task_labels if label.name == "cat").attributes
        }
        self.cat_head_attributes_by_id = {
            attr.id: attr
            for attr in next(
                sl for sl in self.cat_sublabels_by_id.values() if sl.name == "head"
            ).attributes
        }

        # The initial annotation is just to check that it gets erased after auto-annotation
        self.task.update_annotations(
            models.PatchedLabeledDataRequest(
                shapes=[
                    models.LabeledShapeRequest(
                        frame=0,
                        label_id=next(iter(self.task_labels_by_id)),
                        type="rectangle",
                        points=[1.0, 2.0, 3.0, 4.0],
                    ),
                ],
            ),
            action=AnnotationUpdateAction.CREATE,
        )

    def test_detection_rectangle(self):
        spec = cvataa.DetectionFunctionSpec(
            labels=[
                cvataa.label_spec("person", 123),
                cvataa.label_spec("bicycle (should be ignored)", 456),
            ],
        )

        def detect(
            context: cvataa.DetectionFunctionContext, image: PIL.Image.Image
        ) -> list[models.LabeledShapeRequest]:
            assert context.frame_name in {"1.png", "2.png"}
            assert image.width == image.height == 333
            return [
                cvataa.rectangle(
                    123,  # person
                    # produce different coordinates for different images
                    [*image.getpixel((0, 0)), 300 + int(context.frame_name[0])],
                ),
                cvataa.shape(
                    456,  # ignored
                    type="points",
                    points=[1, 1],
                ),
            ]

        cvataa.annotate_task(
            self.client,
            self.task.id,
            namespace(spec=spec, detect=detect),
            clear_existing=True,
            allow_unmatched_labels=True,
        )

        annotations = self.task.get_annotations()
        assert not annotations.tags
        assert not annotations.tracks

        shapes = sorted(annotations.shapes, key=lambda shape: shape.frame)

        assert len(shapes) == 2

        for i, shape in enumerate(shapes):
            assert shape.frame == i
            assert shape.type == models.ShapeType.RECTANGLE
            assert self.task_labels_by_id[shape.label_id].name == "person"
            assert shape.points[3] in {301, 302}

        assert shapes[0].points[0] != shapes[1].points[0]
        assert shapes[0].points[3] != shapes[1].points[3]

    def test_detection_tag(self):
        spec = cvataa.DetectionFunctionSpec(
            labels=[
                cvataa.label_spec("person-tag", 123, type="tag"),
                cvataa.label_spec("person", 456),
            ],
        )

        def detect(
            context: cvataa.DetectionFunctionContext, image: PIL.Image.Image
        ) -> list[models.LabeledImageRequest]:
            return [
                cvataa.tag(123) if context.frame_name == "1.png" else cvataa.tag(456),
            ]

        cvataa.annotate_task(
            self.client,
            self.task.id,
            namespace(spec=spec, detect=detect),
            clear_existing=True,
        )

        annotations = self.task.get_annotations()
        assert not annotations.shapes
        assert not annotations.tracks

        tags = sorted(annotations.tags, key=lambda tag: tag.frame)

        assert len(tags) == 2

        for i, tag in enumerate(tags):
            assert tag.frame == i

        assert self.task_labels_by_id[tags[0].label_id].name == "person-tag"
        assert self.task_labels_by_id[tags[1].label_id].name == "person"

    def test_detection_skeleton(self):
        spec = cvataa.DetectionFunctionSpec(
            labels=[
                cvataa.skeleton_label_spec(
                    "cat",
                    123,
                    [
                        cvataa.keypoint_spec("head", 10),
                        cvataa.keypoint_spec("torso (should be ignored)", 20),
                        cvataa.keypoint_spec("tail", 30),
                    ],
                ),
            ],
        )

        def detect(context, image: PIL.Image.Image) -> list[models.LabeledShapeRequest]:
            assert image.width == image.height == 333
            return [
                cvataa.skeleton(
                    123,  # cat
                    [
                        # ignored
                        cvataa.keypoint(20, [20, 20]),
                        # tail
                        cvataa.keypoint(30, [30, 30]),
                        # head
                        cvataa.keypoint(10, [10, 10]),
                    ],
                ),
            ]

        cvataa.annotate_task(
            self.client,
            self.task.id,
            namespace(spec=spec, detect=detect),
            clear_existing=True,
            allow_unmatched_labels=True,
        )

        annotations = self.task.get_annotations()

        shapes = sorted(annotations.shapes, key=lambda shape: shape.frame)

        assert len(shapes) == 2

        for i, shape in enumerate(shapes):
            assert shape.frame == i
            assert shape.type == models.ShapeType.SKELETON
            assert self.task_labels_by_id[shape.label_id].name == "cat"
            assert len(shape.elements) == 2

            elements = sorted(
                shape.elements, key=lambda s: self.cat_sublabels_by_id[s.label_id].name
            )

            for element in elements:
                assert element.frame == i
                assert element.type == models.ShapeType.POINTS

            assert self.cat_sublabels_by_id[elements[0].label_id].name == "head"
            assert elements[0].points == [10, 10]
            assert self.cat_sublabels_by_id[elements[1].label_id].name == "tail"
            assert elements[1].points == [30, 30]

    def test_detection_attributes(self):
        spec = cvataa.DetectionFunctionSpec(
            labels=[
                cvataa.skeleton_label_spec(
                    "cat",
                    123,
                    [
                        cvataa.keypoint_spec(
                            "head",
                            10,
                            attributes=[
                                cvataa.number_attribute_spec(
                                    "size", 1, number_attribute_values(1, 10, 1)
                                ),
                                cvataa.text_attribute_spec("orientation (should be ignored)", 2),
                            ],
                        ),
                        cvataa.keypoint_spec("tail", 30),
                    ],
                    attributes=[
                        cvataa.select_attribute_spec("color", 1, ["calico", "gray"]),
                        cvataa.text_attribute_spec("name (should be ignored)", 2),
                    ],
                ),
            ],
        )

        def detect(context, image: PIL.Image.Image) -> list[models.LabeledShapeRequest]:
            return [
                cvataa.skeleton(
                    123,  # cat
                    [
                        # head
                        cvataa.keypoint(
                            10,
                            [10, 10],
                            attributes=attribute_vals_from_dict({1: 5, 2: "forward"}),
                        ),
                        # tail
                        cvataa.keypoint(30, [30, 30]),
                    ],
                    attributes=attribute_vals_from_dict({1: "calico", 2: "McFluffy"}),
                ),
            ]

        cvataa.annotate_task(
            self.client,
            self.task.id,
            namespace(spec=spec, detect=detect),
            clear_existing=True,
            allow_unmatched_labels=True,
        )

        annotations = self.task.get_annotations()

        shapes = sorted(annotations.shapes, key=lambda shape: shape.frame)

        assert len(shapes) == 2

        for shape in shapes:
            assert self.task_labels_by_id[shape.label_id].name == "cat"

            assert len(shape.attributes) == 1
            assert self.cat_attributes_by_id[shape.attributes[0].spec_id].name == "color"
            assert shape.attributes[0].value == "calico"

            elements = sorted(
                shape.elements, key=lambda s: self.cat_sublabels_by_id[s.label_id].name
            )

            assert self.cat_sublabels_by_id[elements[0].label_id].name == "head"

            assert len(elements[0].attributes) == 1
            assert self.cat_head_attributes_by_id[elements[0].attributes[0].spec_id].name == "size"
            assert elements[0].attributes[0].value == "5"

    def test_progress_reporting(self):
        spec = cvataa.DetectionFunctionSpec(labels=[])

        def detect(context, image):
            return []

        file = io.StringIO()

        cvataa.annotate_task(
            self.client,
            self.task.id,
            namespace(spec=spec, detect=detect),
            pbar=make_pbar(file),
        )

        assert "100%" in file.getvalue()

    def test_detection_without_clearing(self):
        spec = cvataa.DetectionFunctionSpec(
            labels=[
                cvataa.label_spec("person", 123),
            ],
        )

        def detect(context, image: PIL.Image.Image) -> list[models.LabeledShapeRequest]:
            return [
                cvataa.rectangle(
                    123,  # person
                    [5, 6, 7, 8],
                    rotation=10,
                ),
            ]

        cvataa.annotate_task(
            self.client,
            self.task.id,
            namespace(spec=spec, detect=detect),
            clear_existing=False,
        )

        annotations = self.task.get_annotations()

        shapes = sorted(annotations.shapes, key=lambda shape: (shape.frame, shape.rotation))

        # original annotation
        assert shapes[0].points == [1, 2, 3, 4]
        assert shapes[0].rotation == 0

        # new annotations
        for i in (1, 2):
            assert shapes[i].points == [5, 6, 7, 8]
            assert shapes[i].rotation == 10

    def test_conf_threshold(self):
        spec = cvataa.DetectionFunctionSpec(labels=[])

        received_threshold = None

        def detect(
            context: cvataa.DetectionFunctionContext, image: PIL.Image.Image
        ) -> list[models.LabeledShapeRequest]:
            nonlocal received_threshold
            received_threshold = context.conf_threshold
            return []

        cvataa.annotate_task(
            self.client,
            self.task.id,
            namespace(spec=spec, detect=detect),
            conf_threshold=0.75,
        )

        assert received_threshold == 0.75  # python:S1244 NOSONAR

        cvataa.annotate_task(
            self.client,
            self.task.id,
            namespace(spec=spec, detect=detect),
        )

        assert received_threshold is None

        for bad_threshold in [-0.1, 1.1]:
            with pytest.raises(ValueError):
                cvataa.annotate_task(
                    self.client,
                    self.task.id,
                    namespace(spec=spec, detect=detect),
                    conf_threshold=bad_threshold,
                )

    def test_conv_mask_to_poly(self):
        spec = cvataa.DetectionFunctionSpec(
            labels=[
                cvataa.label_spec("person", 123),
            ],
        )

        received_cmtp = None

        def detect(context, image: PIL.Image.Image) -> list[models.LabeledShapeRequest]:
            nonlocal received_cmtp
            received_cmtp = context.conv_mask_to_poly
            return [cvataa.mask(123, [1, 0, 0, 0, 0])]

        cvataa.annotate_task(
            self.client,
            self.task.id,
            namespace(spec=spec, detect=detect),
            conv_mask_to_poly=False,
        )

        assert received_cmtp is False

        with pytest.raises(cvataa.BadFunctionError, match=".*conv_mask_to_poly.*"):
            cvataa.annotate_task(
                self.client,
                self.task.id,
                namespace(spec=spec, detect=detect),
                conv_mask_to_poly=True,
            )

        assert received_cmtp is True

    @pytest.mark.parametrize(
        ["label_name", "label_type"],
        [
            ("person", "any"),
            ("person-rect", "any"),
            ("person", "rectangle"),
            ("person-rect", "rectangle"),
        ],
    )
    def test_type_compatibility(self, label_name: str, label_type: str) -> None:
        spec = cvataa.DetectionFunctionSpec(
            labels=[
                cvataa.label_spec(label_name, 123, type=label_type),
            ]
        )

        def detect(context, image: PIL.Image.Image) -> list[models.LabeledShapeRequest]:
            return [cvataa.rectangle(123, [1, 2, 3, 4])]

        cvataa.annotate_task(self.client, self.task.id, namespace(spec=spec, detect=detect))

    @pytest.mark.parametrize(
        ["label_name", "conv_mask_to_poly"],
        [
            ("person-mask", False),
            ("person-poly", True),
        ],
    )
    def test_type_compatibility_cmtp(self, label_name: str, conv_mask_to_poly: bool) -> None:
        spec = cvataa.DetectionFunctionSpec(
            labels=[
                cvataa.label_spec(label_name, 123, type="mask"),
            ]
        )

        def detect(
            context: cvataa.DetectionFunctionContext, image: PIL.Image.Image
        ) -> list[models.LabeledShapeRequest]:
            if context.conv_mask_to_poly:
                return [cvataa.polygon(123, [1, 2, 3, 4, 5, 6])]
            else:
                return [cvataa.mask(123, [1, 0, 0, 0, 0])]

        cvataa.annotate_task(
            self.client,
            self.task.id,
            namespace(spec=spec, detect=detect),
            conv_mask_to_poly=conv_mask_to_poly,
        )

    def _test_spec_dataset_mismatch(
        self, exc_match: str, spec: cvataa.DetectionFunctionSpec, *, conv_mask_to_poly: bool = False
    ) -> None:
        def detect(context, image):
            assert False

        with pytest.raises(cvataa.BadFunctionError, match=exc_match):
            cvataa.annotate_task(
                self.client,
                self.task.id,
                namespace(spec=spec, detect=detect),
                conv_mask_to_poly=conv_mask_to_poly,
            )

    def test_label_not_in_dataset(self):
        self._test_spec_dataset_mismatch(
            "not in dataset",
            cvataa.DetectionFunctionSpec(labels=[cvataa.label_spec("dog", 123)]),
        )

    def test_sublabel_not_in_dataset(self):
        self._test_spec_dataset_mismatch(
            "sublabel .+ not in dataset",
            cvataa.DetectionFunctionSpec(
                labels=[
                    cvataa.skeleton_label_spec("cat", 123, [cvataa.keypoint_spec("nose", 1)]),
                ],
            ),
        )

    def test_incompatible_label_type(self):
        self._test_spec_dataset_mismatch(
            "has type 'ellipse' in the function, but 'rectangle' in the dataset",
            cvataa.DetectionFunctionSpec(
                labels=[
                    cvataa.label_spec("person-rect", 123, type="ellipse"),
                ],
            ),
        )

        self._test_spec_dataset_mismatch(
            "has type 'polygon' in the function, but 'mask' in the dataset",
            cvataa.DetectionFunctionSpec(
                labels=[
                    cvataa.label_spec("person-mask", 123, type="mask"),
                ],
            ),
            conv_mask_to_poly=True,
        )

    def test_attribute_not_in_dataset(self):
        self._test_spec_dataset_mismatch(
            "attribute .+ not in dataset",
            cvataa.DetectionFunctionSpec(
                labels=[
                    cvataa.skeleton_label_spec(
                        "cat",
                        123,
                        [],
                        attributes=[cvataa.text_attribute_spec("breed", 1)],
                    ),
                ]
            ),
        )

        self._test_spec_dataset_mismatch(
            "attribute .+ not in dataset",
            cvataa.DetectionFunctionSpec(
                labels=[
                    cvataa.skeleton_label_spec(
                        "cat",
                        123,
                        [
                            cvataa.keypoint_spec(
                                "head",
                                12,
                                attributes=[cvataa.text_attribute_spec("orientation", 1)],
                            ),
                        ],
                    ),
                ]
            ),
        )

    def test_mismatched_attribute_input_type(self):
        self._test_spec_dataset_mismatch(
            "has input type .+ in the function, but .+ in the dataset",
            cvataa.DetectionFunctionSpec(
                labels=[
                    cvataa.skeleton_label_spec(
                        "cat",
                        123,
                        [],
                        attributes=[cvataa.text_attribute_spec("color", 1)],
                    ),
                ]
            ),
        )

        self._test_spec_dataset_mismatch(
            "has input type .+ in the function, but .+ in the dataset",
            cvataa.DetectionFunctionSpec(
                labels=[
                    cvataa.skeleton_label_spec(
                        "cat",
                        123,
                        [
                            cvataa.keypoint_spec(
                                "head",
                                12,
                                attributes=[cvataa.text_attribute_spec("size", 1)],
                            )
                        ],
                    ),
                ]
            ),
        )

    def test_mismatched_attribute_values(self):
        self._test_spec_dataset_mismatch(
            "has values .+ in the function, but .+ in the dataset",
            cvataa.DetectionFunctionSpec(
                labels=[
                    cvataa.skeleton_label_spec(
                        "cat",
                        123,
                        [],
                        attributes=[cvataa.select_attribute_spec("color", 1, ["red", "green"])],
                    ),
                ]
            ),
        )

        self._test_spec_dataset_mismatch(
            "has values .+ in the function, but .+ in the dataset",
            cvataa.DetectionFunctionSpec(
                labels=[
                    cvataa.skeleton_label_spec(
                        "cat",
                        123,
                        [
                            cvataa.keypoint_spec(
                                "head",
                                12,
                                attributes=[
                                    cvataa.number_attribute_spec("size", 1, ["-10", "0", "1"])
                                ],
                            ),
                        ],
                    ),
                ]
            ),
        )

    def _test_bad_function_detect(self, detect, exc_match: str) -> None:
        spec = cvataa.DetectionFunctionSpec(
            labels=[
                cvataa.label_spec("person", 123),
                cvataa.label_spec("person", 124, type="rectangle"),
                cvataa.label_spec("person-rect", 125),
                cvataa.label_spec("person-rect", 126, type="rectangle"),
                cvataa.skeleton_label_spec(
                    "cat",
                    456,
                    [
                        cvataa.keypoint_spec(
                            "head",
                            12,
                            attributes=[
                                cvataa.number_attribute_spec(
                                    "size", 1, number_attribute_values(1, 10, 1)
                                ),
                            ],
                        ),
                        cvataa.keypoint_spec("tail", 34),
                    ],
                    attributes=[cvataa.select_attribute_spec("color", 1, ["gray", "calico"])],
                ),
            ],
        )

        with pytest.raises(cvataa.BadFunctionError, match=exc_match):
            cvataa.annotate_task(self.client, self.task.id, namespace(spec=spec, detect=detect))

    def test_neither_shape_nor_tag(self):
        self._test_bad_function_detect(
            lambda context, image: [...],
            "an object of type",
        )

    def test_preset_shape_id(self):
        self._test_bad_function_detect(
            lambda context, image: [
                models.LabeledShapeRequest(
                    type="rectangle", frame=0, label_id=123, id=1111, points=[1, 2, 3, 4]
                ),
            ],
            "shape with preset id",
        )

    def test_preset_shape_source(self):
        self._test_bad_function_detect(
            lambda context, image: [
                models.LabeledShapeRequest(
                    type="rectangle", frame=0, label_id=123, source="manual", points=[1, 2, 3, 4]
                ),
            ],
            "shape with preset source",
        )

    def test_bad_shape_frame_number(self):
        self._test_bad_function_detect(
            lambda context, image: [
                models.LabeledShapeRequest(
                    type="rectangle",
                    frame=1,
                    label_id=123,
                    points=[1, 2, 3, 4],
                ),
            ],
            "unexpected frame number",
        )

    def test_unknown_label_id(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.rectangle(111, [1, 2, 3, 4]),
            ],
            "unknown label ID",
        )

    def test_preset_element_id(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(
                    456,
                    [
                        models.SubLabeledShapeRequest(
                            type="points", frame=0, label_id=12, id=1111, points=[1, 2]
                        ),
                    ],
                ),
            ],
            "element with preset id",
        )

    def test_preset_element_source(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(
                    456,
                    [
                        models.SubLabeledShapeRequest(
                            type="points", frame=0, label_id=12, source="manual", points=[1, 2]
                        ),
                    ],
                ),
            ],
            "element with preset source",
        )

    def test_bad_element_frame_number(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(
                    456,
                    [
                        models.SubLabeledShapeRequest(
                            type="points", frame=1, label_id=12, points=[1, 2]
                        ),
                    ],
                ),
            ],
            "element with unexpected frame number",
        )

    def test_non_points_element(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(
                    456,
                    [
                        models.SubLabeledShapeRequest(
                            type="rectangle", frame=0, label_id=12, points=[1, 2, 3, 4]
                        ),
                    ],
                ),
            ],
            "element type other than 'points'",
        )

    def test_unknown_sublabel_id(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(456, [cvataa.keypoint(56, [1, 2])]),
            ],
            "unknown sublabel ID",
        )

    def test_multiple_elements_with_same_sublabel(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(
                    456,
                    [
                        cvataa.keypoint(12, [1, 2]),
                        cvataa.keypoint(12, [3, 4]),
                    ],
                ),
            ],
            "multiple elements with same sublabel",
        )

    def test_not_enough_elements(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(456, [cvataa.keypoint(12, [1, 2])]),
            ],
            "with fewer elements than expected",
        )

    def test_non_skeleton_with_elements(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.shape(
                    123,
                    type="rectangle",
                    elements=[cvataa.keypoint(12, [1, 2])],
                ),
            ],
            "non-skeleton shape with elements",
        )

    @pytest.mark.parametrize("label_id", [124, 125, 126])
    def test_incompatible_shape_type(self, label_id: int):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.shape(label_id, type="ellipse"),
            ],
            r"shape of type 'ellipse' \(expected 'rectangle'\)",
        )

    def test_tag_instead_of_shape(self):
        self._test_bad_function_detect(
            lambda context, image: [cvataa.tag(124)],
            r"tag \(expected shape of type 'rectangle'\)",
        )

    def test_attribute_val_with_unknown_id(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(
                    456,
                    [cvataa.keypoint(12, [1, 2]), cvataa.keypoint(34, [3, 4])],
                    attributes=attribute_vals_from_dict({2: "gray"}),
                ),
            ],
            "attribute with unknown ID",
        )

        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(
                    456,
                    [
                        cvataa.keypoint(12, [1, 2], attributes=attribute_vals_from_dict({2: 5})),
                        cvataa.keypoint(34, [3, 4]),
                    ],
                ),
            ],
            "attribute with unknown ID",
        )

    def test_multiple_attribute_vals_with_same_id(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(
                    456,
                    [cvataa.keypoint(12, [1, 2]), cvataa.keypoint(34, [3, 4])],
                    attributes=[
                        models.AttributeValRequest(spec_id=1, value="gray"),
                        models.AttributeValRequest(spec_id=1, value="gray"),
                    ],
                ),
            ],
            "multiple attributes with same ID",
        )

        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(
                    456,
                    [
                        cvataa.keypoint(
                            12,
                            [1, 2],
                            attributes=[
                                models.AttributeValRequest(spec_id=1, value="5"),
                                models.AttributeValRequest(spec_id=1, value="5"),
                            ],
                        ),
                        cvataa.keypoint(34, [3, 4]),
                    ],
                ),
            ],
            "multiple attributes with same ID",
        )

    def test_attribute_val_unsuitable_for_spec(self):
        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(
                    456,
                    [cvataa.keypoint(12, [1, 2]), cvataa.keypoint(34, [3, 4])],
                    attributes=attribute_vals_from_dict({1: "purple"}),
                ),
            ],
            "unsuitable for its attribute",
        )

        self._test_bad_function_detect(
            lambda context, image: [
                cvataa.skeleton(
                    456,
                    [
                        cvataa.keypoint(
                            12,
                            [1, 2],
                            attributes=attribute_vals_from_dict({1: -1}),
                        ),
                        cvataa.keypoint(34, [3, 4]),
                    ],
                ),
            ],
            "unsuitable for its attribute",
        )


if torchvision_models is not None:
    import torch
    import torch.nn as nn

    class FakeTorchvisionClassifier(nn.Module):
        def __init__(self, label_id: int) -> None:
            super().__init__()
            self._label_id = label_id

        def forward(self, images: torch.Tensor) -> torch.Tensor:
            assert isinstance(images, torch.Tensor)
            assert not torch.is_grad_enabled()

            probs = [0.0] * 1000
            # Since the function does a softmax operation over the output,
            # we can't test edge cases by making the final probability exactly 0.75.
            # With this value the final probability is ~0.77.
            probs[self._label_id] = 8.1

            return torch.tensor([probs for image in images])

    def fake_get_classification_model(name: str, weights, test_param):
        assert test_param == "expected_value"

        car_mirror_label_id = weights.meta["categories"].index("car mirror")

        return FakeTorchvisionClassifier(label_id=car_mirror_label_id)

    class FakeTorchvisionDetector(nn.Module):
        def __init__(self, label_id: int) -> None:
            super().__init__()
            self._label_id = label_id

        def forward(self, images: list[torch.Tensor]) -> list[dict]:
            assert isinstance(images, list)
            assert all(isinstance(t, torch.Tensor) for t in images)
            assert not torch.is_grad_enabled()

            return [
                {
                    "boxes": torch.tensor([[1, 2, 3, 4], [5, 6, 7, 8]]),
                    "labels": torch.tensor([self._label_id, self._label_id]),
                    "scores": torch.tensor([0.75, 0.74]),
                }
            ]

    def fake_get_detection_model(name: str, weights, test_param):
        assert test_param == "expected_value"

        car_label_id = weights.meta["categories"].index("car")

        return FakeTorchvisionDetector(label_id=car_label_id)

    class FakeTorchvisionInstanceSegmenter(nn.Module):
        def __init__(self, label_id: int) -> None:
            super().__init__()
            self._label_id = label_id

        def forward(self, images: list[torch.Tensor]) -> list[dict]:
            assert isinstance(images, list)
            assert all(isinstance(t, torch.Tensor) for t in images)
            assert not torch.is_grad_enabled()

            def make_box(im, a1, a2):
                return [im.shape[2] * a1, im.shape[1] * a1, im.shape[2] * a2, im.shape[1] * a2]

            def make_mask(im, a1, a2):
                # creates a rectangular mask with a hole
                mask = torch.full((1, im.shape[1], im.shape[2]), 0.49)
                mask[
                    0,
                    math.ceil(im.shape[1] * a1) : math.floor(im.shape[1] * a2),
                    math.ceil(im.shape[2] * a1) : math.floor(im.shape[2] * a2),
                ] = 0.5
                mask[
                    0,
                    math.ceil(im.shape[1] * a1) + 3 : math.floor(im.shape[1] * a2) - 3,
                    math.ceil(im.shape[2] * a1) + 3 : math.floor(im.shape[2] * a2) - 3,
                ] = 0.49
                return mask

            return [
                {
                    "labels": torch.tensor([self._label_id, self._label_id]),
                    "boxes": torch.tensor(
                        [
                            make_box(im, 1 / 6, 1 / 3),
                            make_box(im, 2 / 3, 5 / 6),
                        ]
                    ),
                    "masks": torch.stack(
                        [
                            make_mask(im, 1 / 6, 1 / 3),
                            make_mask(im, 2 / 3, 5 / 6),
                        ]
                    ),
                    "scores": torch.tensor([0.75, 0.74]),
                }
                for im in images
            ]

    def fake_get_instance_segmentation_model(name: str, weights, test_param):
        assert test_param == "expected_value"

        car_label_id = weights.meta["categories"].index("car")

        return FakeTorchvisionInstanceSegmenter(label_id=car_label_id)

    class FakeTorchvisionSingleMaskSegmenter(nn.Module):
        def __init__(self, label_id: int, mask: torch.Tensor) -> None:
            super().__init__()
            self._label_id = label_id
            self._mask = mask

        def forward(self, images: list[torch.Tensor]) -> list[dict]:
            height, width = self._mask.shape
            assert all(im.shape[1:] == (height, width) for im in images)

            return [
                {
                    "labels": torch.tensor([self._label_id]),
                    "boxes": torch.tensor([[0, 0, width, height]]),
                    "masks": self._mask[None, None],
                    "scores": torch.tensor([1.0]),
                }
                for _ in images
            ]

    class FakeTorchvisionKeypointDetector(nn.Module):
        def __init__(self, label_id: int, keypoint_names: list[str]) -> None:
            super().__init__()
            self._label_id = label_id
            self._keypoint_names = keypoint_names

        def forward(self, images: list[torch.Tensor]) -> list[dict]:
            assert isinstance(images, list)
            assert all(isinstance(t, torch.Tensor) for t in images)
            assert not torch.is_grad_enabled()

            return [
                {
                    "labels": torch.tensor([self._label_id, self._label_id]),
                    "keypoints": torch.tensor(
                        [
                            [
                                [hash(name) % 100, 0, 1 if name.startswith("right_") else 0]
                                for i, name in enumerate(self._keypoint_names)
                            ],
                            [[0, 0, 1] for i, name in enumerate(self._keypoint_names)],
                        ]
                    ),
                    "scores": torch.tensor([0.75, 0.74]),
                }
            ]

    def fake_get_keypoint_detection_model(name: str, weights, test_param):
        assert test_param == "expected_value"

        person_label_id = weights.meta["categories"].index("person")

        return FakeTorchvisionKeypointDetector(
            label_id=person_label_id, keypoint_names=weights.meta["keypoint_names"]
        )


@pytest.mark.skipif(torchvision_models is None, reason="torchvision is not installed")
class TestAutoAnnotationFunctions:
    @pytest.fixture(autouse=True)
    def setup(
        self,
        tmp_path: Path,
        fxt_login: tuple[Client, str],
    ):
        self.client = fxt_login[0]

        self.image_dir = tmp_path / "images"
        self.image_dir.mkdir()

    def _create_task(self, labels):
        self.image = generate_image_file("1.png", size=(100, 100))
        image_path = self.image_dir / self.image.name
        image_path.write_bytes(self.image.getbuffer())

        self.task = self.client.tasks.create_from_data(
            models.TaskWriteRequest("Auto-annotation test task", labels=labels),
            resources=[image_path],
        )

        task_labels = self.task.get_labels()
        self.task_labels_by_id = {label.id: label for label in task_labels}

    def test_torchvision_classification(self, monkeypatch: pytest.MonkeyPatch):
        self._create_task([models.PatchedLabelRequest(name="car mirror", type="tag")])

        monkeypatch.setattr(torchvision_models, "get_model", fake_get_classification_model)

        import cvat_sdk.auto_annotation.functions.torchvision_classification as tc

        func = tc.create("resnet50", "IMAGENET1K_V2", test_param="expected_value")

        cvataa.annotate_task(
            self.client,
            self.task.id,
            func,
            allow_unmatched_labels=True,
            conf_threshold=0.75,
        )

        annotations = self.task.get_annotations()

        assert len(annotations.tags) == 1
        assert self.task_labels_by_id[annotations.tags[0].label_id].name == "car mirror"

        cvataa.annotate_task(
            self.client,
            self.task.id,
            func,
            allow_unmatched_labels=True,
            conf_threshold=0.9,
            clear_existing=True,
        )

        annotations = self.task.get_annotations()

        assert len(annotations.tags) == 0

    def test_torchvision_detection(self, monkeypatch: pytest.MonkeyPatch):
        self._create_task([models.PatchedLabelRequest(name="car", type="rectangle")])

        monkeypatch.setattr(torchvision_models, "get_model", fake_get_detection_model)

        import cvat_sdk.auto_annotation.functions.torchvision_detection as td

        cvataa.annotate_task(
            self.client,
            self.task.id,
            td.create("fasterrcnn_resnet50_fpn_v2", "COCO_V1", test_param="expected_value"),
            allow_unmatched_labels=True,
            conf_threshold=0.75,
        )

        annotations = self.task.get_annotations()

        assert len(annotations.shapes) == 1
        assert self.task_labels_by_id[annotations.shapes[0].label_id].name == "car"
        assert annotations.shapes[0].type == models.ShapeType.RECTANGLE
        assert annotations.shapes[0].points == [1, 2, 3, 4]

    def test_torchvision_instance_segmentation(self, monkeypatch: pytest.MonkeyPatch):
        self._create_task([models.PatchedLabelRequest(name="car")])

        monkeypatch.setattr(torchvision_models, "get_model", fake_get_instance_segmentation_model)

        import cvat_sdk.auto_annotation.functions.torchvision_instance_segmentation as tis
        from cvat_sdk.masks import encode_mask

        cvataa.annotate_task(
            self.client,
            self.task.id,
            tis.create("maskrcnn_resnet50_fpn_v2", "COCO_V1", test_param="expected_value"),
            allow_unmatched_labels=True,
            conf_threshold=0.75,
        )

        annotations = self.task.get_annotations()

        assert len(annotations.shapes) == 1
        assert self.task_labels_by_id[annotations.shapes[0].label_id].name == "car"

        expected_bitmap = torch.zeros((100, 100), dtype=torch.bool)
        expected_bitmap[17:33, 17:33] = True
        expected_bitmap[20:30, 20:30] = False

        assert annotations.shapes[0].type == models.ShapeType.MASK
        assert annotations.shapes[0].points == encode_mask(expected_bitmap, [16, 16, 34, 34])

        cvataa.annotate_task(
            self.client,
            self.task.id,
            tis.create("maskrcnn_resnet50_fpn_v2", "COCO_V1", test_param="expected_value"),
            allow_unmatched_labels=True,
            conf_threshold=0.75,
            conv_mask_to_poly=True,
            clear_existing=True,
        )

        annotations = self.task.get_annotations()

        assert len(annotations.shapes) == 1
        assert self.task_labels_by_id[annotations.shapes[0].label_id].name == "car"
        assert annotations.shapes[0].type == models.ShapeType.POLYGON

        # We shouldn't rely on the exact result of polygon conversion,
        # since it depends on a 3rd-party library. Instead, we'll just
        # check that all points are within the expected area.
        for x, y in zip(*[iter(annotations.shapes[0].points)] * 2):
            assert expected_bitmap[math.floor(y), math.floor(x)]

    def _annotate_with_mask_polygons(
        self, monkeypatch: pytest.MonkeyPatch, mask: "torch.Tensor"
    ) -> list[models.LabeledShape]:
        self._create_task([models.PatchedLabelRequest(name="car")])

        def fake_get_model(name: str, weights):
            return FakeTorchvisionSingleMaskSegmenter(
                label_id=weights.meta["categories"].index("car"), mask=mask
            )

        monkeypatch.setattr(torchvision_models, "get_model", fake_get_model)

        import cvat_sdk.auto_annotation.functions.torchvision_instance_segmentation as tis

        cvataa.annotate_task(
            self.client,
            self.task.id,
            tis.create("maskrcnn_resnet50_fpn_v2", "COCO_V1"),
            allow_unmatched_labels=True,
            conv_mask_to_poly=True,
        )

        shapes = self.task.get_annotations().shapes
        assert all(shape.type.value == "polygon" for shape in shapes)

        return shapes

    @staticmethod
    def _polygon_area(points: list[float]) -> float:
        xs, ys = points[::2], points[1::2]
        return abs(
            sum(
                x1 * y2 - x2 * y1
                for x1, y1, x2, y2 in zip(xs, ys, xs[1:] + xs[:1], ys[1:] + ys[:1])
            )
            / 2
        )

    # Regression test for https://github.com/cvat-ai/cvat/issues/11479
    @pytest.mark.parametrize(
        "regions, notches",
        [
            pytest.param([(20, 30, 60, 70)], [], id="interior"),
            pytest.param([(0, 30, 40, 70)], [], id="one edge"),
            pytest.param([(0, 30, 100, 70)], [], id="opposite edges"),
            pytest.param([(0, 0, 100, 100)], [], id="full image"),
            pytest.param([(0, 0, 30, 30), (60, 70, 100, 100)], [], id="separate corners"),
            pytest.param([(40, 5, 43, 91)], [], id="thin vertical interior"),
            pytest.param([(0, 5, 3, 91)], [], id="thin vertical at edge"),
            pytest.param([(20, 40, 80, 43)], [], id="thin horizontal interior"),
            pytest.param([(20, 0, 80, 3)], [], id="thin horizontal at edge"),
            pytest.param([(5, 40, 95, 44)], [(8, 42, 92, 44)], id="thin with notch"),
        ],
    )
    def test_torchvision_instance_segmentation_polygons_match_mask_regions(
        self,
        monkeypatch: pytest.MonkeyPatch,
        regions: list[tuple[int, int, int, int]],
        notches: list[tuple[int, int, int, int]],
    ):
        mask = torch.zeros((100, 100))
        for left, top, right, bottom in regions:
            mask[top:bottom, left:right] = 1
        for left, top, right, bottom in notches:
            mask[top:bottom, left:right] = 0

        shapes = self._annotate_with_mask_polygons(monkeypatch, mask)
        assert len(shapes) == len(regions)

        for shape, region in zip(sorted(shapes, key=lambda s: min(s.points[::2])), regions):
            xs, ys = shape.points[::2], shape.points[1::2]
            bounds = (min(xs), min(ys), max(xs), max(ys))

            # Polygon simplification can cut corners, so a side can end up
            # slightly inside the region, but never outside it.
            assert bounds == pytest.approx(region, abs=0.51)

            left, top, right, bottom = bounds
            tolerance = 1e-6
            assert left >= region[0] - tolerance
            assert top >= region[1] - tolerance
            assert right <= region[2] + tolerance
            assert bottom <= region[3] + tolerance

            # A polygon collapsed into a line or a triangle can still have the right bounds.
            mask_area = mask[region[1] : region[3], region[0] : region[2]].sum().item()
            assert self._polygon_area(shape.points) == pytest.approx(mask_area, rel=0.05)

    @pytest.mark.parametrize(
        "region",
        [
            pytest.param((0, 30, 40, 70), id="one edge"),
            pytest.param((0, 0, 100, 100), id="full image"),
        ],
    )
    def test_torchvision_instance_segmentation_polygons_include_threshold_values_at_edges(
        self, monkeypatch: pytest.MonkeyPatch, region: tuple[int, int, int, int]
    ):
        left, top, right, bottom = region
        mask = torch.zeros((100, 100))
        mask[top:bottom, left:right] = 0.5

        shapes = self._annotate_with_mask_polygons(monkeypatch, mask)

        assert len(shapes) == 1
        points = shapes[0].points
        xs, ys = points[::2], points[1::2]

        # Contours are interpolated between pixel centers, so for pixels
        # exactly at the threshold they go through the centers of the outer pixels.
        assert (min(xs), min(ys), max(xs), max(ys)) == pytest.approx(
            (left + 0.5, top + 0.5, right - 0.5, bottom - 0.5), abs=0.1
        )
        expected_area = (right - left - 1) * (bottom - top - 1)
        assert self._polygon_area(points) == pytest.approx(expected_area, rel=0.05)

    def test_torchvision_keypoint_detection(self, monkeypatch: pytest.MonkeyPatch):
        self._create_task(
            [
                models.PatchedLabelRequest(
                    name="person",
                    type="skeleton",
                    sublabels=[
                        models.SublabelRequest(name="left_eye"),
                        models.SublabelRequest(name="right_eye"),
                    ],
                ),
            ]
        )
        person_label = next(
            label for label in self.task_labels_by_id.values() if label.name == "person"
        )
        person_sublabels_by_id = {sl.id: sl for sl in person_label.sublabels}

        monkeypatch.setattr(torchvision_models, "get_model", fake_get_keypoint_detection_model)

        import cvat_sdk.auto_annotation.functions.torchvision_keypoint_detection as tkd

        cvataa.annotate_task(
            self.client,
            self.task.id,
            tkd.create("keypointrcnn_resnet50_fpn", "COCO_V1", test_param="expected_value"),
            allow_unmatched_labels=True,
            conf_threshold=0.75,
        )

        annotations = self.task.get_annotations()

        assert len(annotations.shapes) == 1
        assert self.task_labels_by_id[annotations.shapes[0].label_id].name == "person"
        assert annotations.shapes[0].type == models.ShapeType.SKELETON
        assert len(annotations.shapes[0].elements) == 2

        elements = sorted(
            annotations.shapes[0].elements,
            key=lambda e: person_sublabels_by_id[e.label_id].name,
        )

        assert person_sublabels_by_id[elements[0].label_id].name == "left_eye"
        assert elements[0].points[0] == hash("left_eye") % 100
        assert elements[0].occluded

        assert person_sublabels_by_id[elements[1].label_id].name == "right_eye"
        assert elements[1].points[0] == hash("right_eye") % 100
        assert not elements[1].occluded
