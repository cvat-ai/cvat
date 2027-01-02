# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import pytest
from model_handler import (
    LABEL_NAME,
    RECTANGLE_SHAPE_TYPE,
    TEXT_ATTRIBUTE_NAME,
    ModelHandler,
    convert_ocr_output,
)
from PIL import Image, ImageDraw, ImageFont

QUAD = [[43.0, 49.0], [386.0, 49.0], [386.0, 85.0], [43.0, 85.0]]
IMAGE_SIZE = (640, 300)


def test_can_convert_ocr_result_to_rectangle_with_text_attribute():
    annotations = convert_ocr_output([[QUAD, "HELLO", 0.99]], image_size=IMAGE_SIZE, threshold=0.5)

    assert annotations == [
        {
            "label": LABEL_NAME,
            "type": RECTANGLE_SHAPE_TYPE,
            "points": [43.0, 49.0, 386.0, 85.0],
            "attributes": [{"name": TEXT_ATTRIBUTE_NAME, "value": "HELLO"}],
            "confidence": "0.99",
        }
    ]


def test_can_convert_rotated_quad_to_axis_aligned_rectangle():
    quad = [[10.0, 30.0], [50.0, 20.0], [52.0, 36.0], [12.0, 46.0]]

    annotations = convert_ocr_output([[quad, "TILTED", 0.9]], image_size=(100, 100), threshold=0.5)

    assert annotations[0]["points"] == [10.0, 20.0, 52.0, 46.0]


@pytest.mark.parametrize(
    ("threshold", "expected_texts"),
    [(0.5, ["CONFIDENT"]), (0.3, ["CONFIDENT", "UNSURE"])],
)
def test_filters_results_by_confidence_threshold(threshold, expected_texts):
    ocr_output = [
        [QUAD, "CONFIDENT", 0.9],
        [[[0.0, 100.0], [100.0, 100.0], [100.0, 150.0], [0.0, 150.0]], "UNSURE", 0.4],
    ]

    annotations = convert_ocr_output(ocr_output, image_size=IMAGE_SIZE, threshold=threshold)

    assert [annotation["attributes"][0]["value"] for annotation in annotations] == expected_texts


def test_can_clamp_rectangle_to_image_bounds():
    quad = [[-5.0, -3.0], [650.0, -3.0], [650.0, 310.0], [-5.0, 310.0]]

    annotations = convert_ocr_output([[quad, "EDGE", 0.9]], image_size=IMAGE_SIZE, threshold=0.5)

    assert annotations[0]["points"] == [0.0, 0.0, 640.0, 300.0]


def test_can_skip_empty_text_and_degenerate_rectangles():
    ocr_output = [
        [QUAD, "", 0.9],
        [[[10.0, 10.0], [10.0, 10.0], [10.0, 10.0], [10.0, 10.0]], "POINT", 0.9],
        [[[700.0, 10.0], [750.0, 10.0], [750.0, 50.0], [700.0, 50.0]], "OUTSIDE", 0.9],
    ]

    assert convert_ocr_output(ocr_output, image_size=IMAGE_SIZE, threshold=0.5) == []


def test_can_handle_empty_ocr_output():
    assert convert_ocr_output(None, image_size=IMAGE_SIZE, threshold=0.5) == []
    assert convert_ocr_output([], image_size=IMAGE_SIZE, threshold=0.5) == []


def test_can_recognize_text_in_image():
    image = Image.new("RGB", (520, 160), "white")
    ImageDraw.Draw(image).text(
        (30, 40), "CVAT OCR 123", fill="black", font=ImageFont.load_default(size=48)
    )

    annotations = ModelHandler().infer(image, threshold=0.5)

    assert len(annotations) == 1
    annotation = annotations[0]
    assert annotation["label"] == LABEL_NAME
    assert annotation["type"] == RECTANGLE_SHAPE_TYPE
    assert annotation["attributes"][0]["name"] == TEXT_ATTRIBUTE_NAME
    assert annotation["attributes"][0]["value"].replace(" ", "") == "CVATOCR123"
    xtl, ytl, xbr, ybr = annotation["points"]
    assert 0 <= xtl < xbr <= image.width
    assert 0 <= ytl < ybr <= image.height


def test_can_handle_image_without_text():
    image = Image.new("RGB", (320, 120), "white")

    assert ModelHandler().infer(image, threshold=0.5) == []
