# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import numpy as np
import PIL.Image
import PIL.ImageDraw

from cvat_sdk import models
from cvat_sdk.datasets.common import UnsupportedDatasetError
from cvat_sdk.masks import decode_mask


def shape_bbox(shape: models.LabeledShape) -> tuple[float, float, float, float]:
    """
    Return the unrotated bounding box as (x_min, y_min, x_max, y_max).
    Raise `UnsupportedDatasetError` for non-finite coordinates or non-positive dimensions
    in float32.
    """
    shape_type = shape.type.value

    if shape_type == "mask":
        if len(shape.points) < 5:
            raise ValueError("encoded mask has too few elements")

        # CVAT mask bounds include the last pixel; torchvision bounds exclude it.
        x1, y1, x2, y2 = shape.points[-4:]
        box = x1, y1, x2 + 1, y2 + 1
    elif shape_type == "ellipse":
        cx, cy, right, top = shape.points
        rx, ry = abs(right - cx), abs(top - cy)
        box = cx - rx, cy - ry, cx + rx, cy + ry
    elif shape_type in {"rectangle", "polygon", "polyline", "points"}:
        xs, ys = shape.points[::2], shape.points[1::2]
        box = min(xs), min(ys), max(xs), max(ys)
    else:
        raise AssertionError(f"unsupported shape type: {shape_type!r}")

    # Coordinates can overflow or round to the same value in the float32 target tensor.
    with np.errstate(over="ignore"):
        x1, y1, x2, y2 = map(np.float32, box)
    if not (-np.inf < x1 < x2 < np.inf and -np.inf < y1 < y2 < np.inf):
        raise UnsupportedDatasetError(
            f"Invalid bounding box {box} for {shape_type} on frame {shape.frame}: "
            "expected finite coordinates and positive width and height in float32"
        )

    return box


def draw_mask(shape: models.LabeledShape, image_size: tuple[int, int]) -> np.ndarray:
    """Return a writable boolean mask for an image of size (width, height)."""
    shape_type = shape.type.value

    if shape_type == "mask":
        width, height = image_size
        return decode_mask(shape.points, image_width=width, image_height=height)

    if shape_type == "polygon":
        image = PIL.Image.new("1", image_size)
        PIL.ImageDraw.Draw(image).polygon(shape.points, fill=1)
        return np.array(image)

    raise AssertionError(f"unsupported shape type: {shape_type!r}")
