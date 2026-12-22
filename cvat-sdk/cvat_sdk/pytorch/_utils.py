# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import numpy as np
import PIL.Image
import PIL.ImageDraw

from cvat_sdk import models
from cvat_sdk.masks import decode_mask


def shape_bbox(shape: models.LabeledShape) -> tuple[float, float, float, float]:
    """
    Return the unrotated bounding box of a CVAT shape as (x_min, y_min, x_max, y_max).

    For mask shapes, the bounding box is read from the encoded mask points. CVAT stores
    the lower-right mask coordinates inclusively, so they are converted to the exclusive
    coordinates expected by torchvision targets.
    """

    if shape.type.value == "mask":
        if len(shape.points) < 5:
            raise ValueError("encoded mask has too few elements")

        x1, y1, x2, y2 = shape.points[-4:]
        return x1, y1, x2 + 1, y2 + 1

    if shape.type.value == "ellipse":
        # Ellipses store the center and the right/top radius endpoints, not box corners.
        cx, cy, edge_x, edge_y = shape.points
        rx, ry = abs(edge_x - cx), abs(edge_y - cy)
        return cx - rx, cy - ry, cx + rx, cy + ry

    x_coords = shape.points[0::2]
    y_coords = shape.points[1::2]

    return min(x_coords), min(y_coords), max(x_coords), max(y_coords)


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
