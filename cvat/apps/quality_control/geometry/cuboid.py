# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Volumetric IoU for oriented cuboids.

Each cuboid is specified by its center, three intrinsic XYZ Euler angles in
radians, and three full side lengths, in that order.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation

_SIGNS = np.array(list(itertools.product((-1, 1), repeat=3)))
_FACES = ((0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5))
_EPS = 64 * np.finfo(float).eps
IOU_TOLERANCE = float(_EPS)
# One margin for clipping and one for subsequent floating-point roundoff.
_VOLUME_TOLERANCE_FACTOR = 2


@dataclass(frozen=True)
class CuboidGeometry:
    center: np.ndarray
    rotation: np.ndarray
    size: np.ndarray
    offsets: np.ndarray
    extent: np.ndarray

    @classmethod
    def from_points(cls, points: ArrayLike) -> CuboidGeometry:
        values = np.asarray(points, dtype=float)
        if values.shape != (9,) or not np.isfinite(values).all():
            raise ValueError("A cuboid must contain nine finite coordinates")
        size = values[6:9].copy()
        if (size < 0).any():
            raise ValueError("Cuboid side lengths must be nonnegative")
        rotation = Rotation.from_euler("XYZ", values[3:6]).as_matrix()
        # Rotate signed half-size vectors to obtain vertices relative to the center.
        offsets = (_SIGNS * (size / 2)) @ rotation.T
        # Project the rotated half-axes onto world axes for the AABB half-extents.
        return cls(values[:3].copy(), rotation, size, offsets, np.abs(rotation) @ (size / 2))


def _clip(polygon: list[np.ndarray], axis: int, bound: float, direction: int):
    # Sutherland-Hodgman clipping against one axis-aligned halfspace:
    # direction=1 keeps coordinate <= bound, direction=-1 keeps coordinate >= bound.
    # Distances up to _EPS outside the plane still count as inside.
    if not polygon:
        return []
    result = []
    previous = polygon[-1]
    previous_distance = direction * (previous[axis] - bound)
    for current in polygon:
        distance = direction * (current[axis] - bound)
        if (distance <= _EPS) != (previous_distance <= _EPS):
            # Signed distance varies linearly along the edge, so its zero is at
            # t = d_previous / (d_previous - d_current). Different classifications
            # imply a nonzero denominator. The tolerance band can put the zero
            # outside the segment; clamp t to retain the nearest endpoint then.
            t = np.clip(previous_distance / (previous_distance - distance), 0, 1)
            result.append(previous + t * (current - previous))
        if distance <= _EPS:
            result.append(current)
        previous, previous_distance = current, distance
    return result


def cuboid_iou(a: CuboidGeometry, b: CuboidGeometry) -> float:
    """Compute the intersection volume divided by the union volume.

    Check for zero volume, disjoint bounds, and identical boxes first. Translate
    and scale the boxes about the midpoint between their centers. Clip the faces
    of each box against the other one, then apply PCA whitening to the intersection
    vertices before computing their convex hull. Restore the intersection volume from
    the whitening scale and divide by the union volume to get IoU.
    """
    if (a.size == 0).any() or (b.size == 0).any():
        return 0.0
    delta = b.center - a.center
    if (np.abs(delta) >= a.extent + b.extent).any():
        return 0.0
    if (
        np.array_equal(a.size, b.size)
        and np.array_equal(a.rotation, b.rotation)
        and not delta.any()
    ):
        return 1.0

    # Express lengths in units of the longest side so _EPS is relative to box size.
    # Keep positions relative to the centers instead of adding world-space origins.
    scale = max(float(a.size.max()), float(b.size.max()))
    sizes = (a.size / scale, b.size / scale)
    # Place the centers at +/- (delta / scale) / 2 for a symmetric origin.
    center_offset = delta / scale / 2
    centers = (-center_offset, center_offset)
    vertices = (a.offsets / scale + centers[0], b.offsets / scale + centers[1])
    rotations = (a.rotation, b.rotation)
    points = []
    # The intersection boundary consists of patches of faces from either box.
    # Both directions are needed, including when one box contains the other.
    for subject, clip_box in ((0, 1), (1, 0)):
        # In the clip box's local frame, its six planes are coordinate bounds
        # +/- half_size, so clipping does not need rotated plane equations.
        local_vertices = (vertices[subject] - centers[clip_box]) @ rotations[clip_box]
        half_size = sizes[clip_box] / 2
        for face in _FACES:
            polygon = [local_vertices[i] for i in face]
            for axis in range(3):
                polygon = _clip(polygon, axis, half_size[axis], 1)
                polygon = _clip(polygon, axis, -half_size[axis], -1)
            # Combine vertices from both boxes in the shared normalized frame.
            points.extend(p @ rotations[clip_box].T + centers[clip_box] for p in polygon)

    unique = []
    # Faces share vertices. Sort before tolerance-based deduplication so a change
    # in face order selects the same representatives of near-duplicates.
    for point in sorted(points, key=tuple):
        if not any(np.max(np.abs(point - other)) <= _EPS for other in unique):
            unique.append(point)
    if len(unique) < 4:
        return 0.0
    points = np.asarray(unique)
    # Center the cloud and factor P = U @ diag(s) @ Vt. The columns of U are
    # orthonormal, giving Qhull balanced directional scales even for a thin slab.
    hull_points, singular_values, _ = np.linalg.svd(
        points - points.mean(axis=0), full_matrices=False
    )
    # A negligible third singular value means no resolvable 3D volume at _EPS.
    if singular_values[-1] <= _EPS:
        return 0.0
    # Vt is orthogonal, so only diag(s) changes volume. Restore the pre-whitening
    # volume with the absolute determinant |det(diag(s) @ Vt)| = prod(s).
    intersection = float(ConvexHull(hull_points).volume * np.prod(singular_values))
    volumes = [float(np.prod(size)) for size in sizes]
    # Clipping can retain vertices up to _EPS outside a face. A boundary displacement
    # d changes a box's volume by surface_area * d to first order. Check both boxes:
    # equal-volume boxes can have different surface areas and thus different slack.
    volume_tolerances = [
        _VOLUME_TOLERANCE_FACTOR * _EPS * 2 * (x * y + x * z + y * z) for x, y, z in sizes
    ]
    if any(
        intersection > volume + tolerance for volume, tolerance in zip(volumes, volume_tolerances)
    ):
        raise ArithmeticError("Cuboid intersection exceeds the smaller cuboid volume")
    # Limit only the overshoot accepted by the volume tolerances above.
    intersection = min(intersection, *volumes)
    result = intersection / (sum(volumes) - intersection)
    # Exact overlap is reachable at threshold 1, including symmetric rotations.
    return 1.0 if abs(1 - result) <= IOU_TOLERANCE else float(result)
