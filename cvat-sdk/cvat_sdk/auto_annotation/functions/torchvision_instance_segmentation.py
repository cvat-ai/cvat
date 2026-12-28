# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import math
from collections.abc import Iterator

import numpy as np
import PIL.Image
import torch
from skimage import measure
from torch import Tensor

import cvat_sdk.auto_annotation as cvataa
import cvat_sdk.models as models
from cvat_sdk.masks import encode_mask

from ._torchvision import TorchvisionFunction


def _signed_area(contour: np.ndarray) -> float:
    ys, xs = contour.T

    # This is the shoelace formula. For contours returned by find_contours,
    # the result is positive for outer boundaries and negative for holes.
    return (np.sum(xs * np.roll(ys, -1)) - np.sum(ys * np.roll(xs, -1))) / 2


def _generate_shapes(
    context: cvataa.DetectionFunctionContext, box: Tensor, mask: Tensor, label: Tensor
) -> Iterator[models.LabeledShapeRequest]:
    LEVEL = 0.5
    MIN_AREA_RATIO = 0.9

    if context.conv_mask_to_poly:
        # Since we treat mask values of exactly LEVEL as true, we'd like them
        # to also be considered high by find_contours. And for that, the level
        # parameter must be slightly less than LEVEL.
        # A background border closes contours that touch an image edge.
        padded_mask = np.pad(mask[0].detach().numpy(), 1, constant_values=0)
        contours = measure.find_contours(padded_mask, level=math.nextafter(LEVEL, 0))

        for contour in contours:
            # find_contours puts pixel centers at integer coordinates, while in the output,
            # pixel i must span from i to i + 1. So add 0.5, and subtract 1 for the padding.
            contour += 0.5 - 1

            area = _signed_area(contour)
            if area <= 0:
                continue

            # Simplification can collapse a thin object into a line or a triangle,
            # or fill a notch in it. If the area changes too much, retry with a subpixel
            # tolerance, which still removes the redundant points on straight edges.
            for tolerance in (2.5, 0.25):
                approx_contour = measure.approximate_polygon(contour, tolerance=tolerance)
                area_ratio = _signed_area(approx_contour) / area
                if MIN_AREA_RATIO <= area_ratio <= 1 / MIN_AREA_RATIO:
                    break
            else:
                approx_contour = contour

            yield cvataa.polygon(label.item(), approx_contour[:, ::-1].ravel().tolist())

    else:
        yield cvataa.mask(label.item(), encode_mask(mask[0] >= LEVEL, box.tolist()))


class _TorchvisionInstanceSegmentationFunction(TorchvisionFunction):
    _label_type = "mask"

    @torch.no_grad()
    def detect(
        self, context: cvataa.DetectionFunctionContext, image: PIL.Image.Image
    ) -> list[models.LabeledShapeRequest]:
        conf_threshold = context.conf_threshold or 0
        results = self._model([self._transforms(image)])

        return [
            shape
            for result in results
            for box, mask, label, score in zip(
                result["boxes"], result["masks"], result["labels"], result["scores"]
            )
            if score >= conf_threshold
            for shape in _generate_shapes(context, box, mask, label)
        ]


create = _TorchvisionInstanceSegmentationFunction
