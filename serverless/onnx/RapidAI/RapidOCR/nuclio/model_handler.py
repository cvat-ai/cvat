# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image
from rapidocr_onnxruntime import RapidOCR

LABEL_NAME = "text"
TEXT_ATTRIBUTE_NAME = "text"
RECTANGLE_SHAPE_TYPE = "rectangle"


def convert_ocr_output(
    ocr_output: list[list[Any]] | None,
    *,
    image_size: tuple[int, int],
    threshold: float,
) -> list[dict[str, Any]]:
    """
    Convert RapidOCR results into CVAT detector annotations.

    Each item of `ocr_output` is a `[box, text, confidence]` triple, where `box` is a
    quadrilateral of 4 `[x, y]` points. Every recognized text region becomes an
    axis-aligned rectangle clipped to `image_size` (width, height). Results with
    confidence below `threshold`, empty texts and regions that are empty after
    clipping are skipped.
    """
    if not ocr_output:
        return []

    image_width, image_height = image_size
    annotations = []
    for box, text, confidence in ocr_output:
        if not text or confidence < threshold:
            continue

        xs = [point[0] for point in box]
        ys = [point[1] for point in box]
        xtl = max(0.0, float(min(xs)))
        ytl = max(0.0, float(min(ys)))
        xbr = min(float(image_width), float(max(xs)))
        ybr = min(float(image_height), float(max(ys)))
        if xbr <= xtl or ybr <= ytl:
            continue

        annotations.append(
            {
                "label": LABEL_NAME,
                "type": RECTANGLE_SHAPE_TYPE,
                "points": [xtl, ytl, xbr, ybr],
                "attributes": [{"name": TEXT_ATTRIBUTE_NAME, "value": text}],
                "confidence": str(float(confidence)),
            }
        )

    return annotations


class ModelHandler:
    def __init__(self) -> None:
        # Confidence filtering is done in convert_ocr_output() so that the CVAT
        # threshold can be lower than the default RapidOCR threshold.
        self._ocr = RapidOCR(text_score=0)

    def infer(self, image: Image.Image, threshold: float = 0.5) -> list[dict[str, Any]]:
        """Recognize text in an RGB image and return CVAT detector annotations."""
        ocr_output, _ = self._ocr(np.asarray(image))
        return convert_ocr_output(ocr_output, image_size=image.size, threshold=threshold)
