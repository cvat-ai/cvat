# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import numpy as np
import PIL.Image
import PIL.ImageDraw

from cvat_sdk import models
from cvat_sdk.masks import decode_mask


def shape_bbox(shape: models.LabeledShape) -> tuple[float, float, float, float]:
    """Return the axis-aligned bounding box as (x_min, y_min, x_max, y_max)."""
    match shape.type:
        case models.ShapeType.MASK:
            if len(shape.points) < 5:
                raise ValueError("encoded mask has too few elements")

            # CVAT mask bounds include the last pixel; torchvision bounds exclude it.
            x1, y1, x2, y2 = shape.points[-4:]
            return x1, y1, x2 + 1, y2 + 1
        case models.ShapeType.ELLIPSE:
            cx, cy, right, top = shape.points
            rx, ry = abs(right - cx), abs(top - cy)
            return cx - rx, cy - ry, cx + rx, cy + ry
        case (
            models.ShapeType.RECTANGLE
            | models.ShapeType.POLYGON
            | models.ShapeType.POLYLINE
            | models.ShapeType.POINTS
        ):
            xs, ys = shape.points[::2], shape.points[1::2]
            return min(xs), min(ys), max(xs), max(ys)
        case _:
            raise AssertionError(f"unsupported shape type: {shape.type.value!r}")


def draw_mask(shape: models.LabeledShape, image_size: tuple[int, int]) -> np.ndarray:
    """Return a writable boolean mask for an image of size (width, height)."""
    match shape.type:
        case models.ShapeType.MASK:
            width, height = image_size
            return decode_mask(shape.points, image_width=width, image_height=height)
        case models.ShapeType.POLYGON:
            image = PIL.Image.new("1", image_size)
            PIL.ImageDraw.Draw(image).polygon(shape.points, fill=1)
            return np.array(image)
        case _:
            raise AssertionError(f"unsupported shape type: {shape.type.value!r}")
