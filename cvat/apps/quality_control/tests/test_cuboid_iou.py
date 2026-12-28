# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Geometry-only tests: no Django, database, annotation providers or report mocks."""

import itertools
import unittest
from math import pi, sqrt

import numpy as np
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation

from cvat.apps.quality_control.geometry.cuboid import CuboidGeometry, cuboid_iou


def box(*, center=(0, 0, 0), size=(2, 2, 2), angles=(0, 0, 0)):
    return np.array([*center, *angles, *size], dtype=float)


def iou(a, b):
    return cuboid_iou(CuboidGeometry.from_points(a), CuboidGeometry.from_points(b))


def intersection_oracle(a, b):
    """Intersect triples of halfspace planes, independently of the face-clipping code.

    Construct planes directly from the input, without using CuboidGeometry or its
    vertices, extents, rotation matrices, tolerances or containment shortcuts.
    """
    normals, bounds = [], []
    for points in (a, b):
        rotation = Rotation.from_euler("XYZ", points[3:6]).as_matrix()
        # Each face defines n @ x <= n @ center + side_length / 2.
        for axis, sign in itertools.product(range(3), (-1, 1)):
            normal = sign * rotation[:, axis]
            normals.append(normal)
            bounds.append(normal @ points[:3] + points[6 + axis] / 2)
    normals, bounds = np.array(normals), np.array(bounds)
    vertices = []
    # A vertex lies on at least three boundary planes. Intersect independent
    # triples, then keep only the points inside all twelve halfspaces.
    for indices in itertools.combinations(range(12), 3):
        planes = normals[list(indices)]
        if abs(np.linalg.det(planes)) < 1e-12:
            continue
        point = np.linalg.solve(planes, bounds[list(indices)])
        if (normals @ point <= bounds + 1e-10).all():
            vertices.append(point)
    if len(vertices) < 4 or np.linalg.matrix_rank(np.array(vertices) - vertices[0]) < 3:
        return 0.0
    intersection = ConvexHull(vertices).volume
    return intersection / (np.prod(a[6:]) + np.prod(b[6:]) - intersection)


class TestCuboidIoU(unittest.TestCase):
    def assert_iou(
        self, a: np.ndarray, b: np.ndarray, expected: float, *, places: int = 10
    ) -> None:
        results = []
        for first, second in ((a, b), (b, a)):
            actual = iou(first, second)
            self.assertTrue(np.isfinite(actual))
            self.assertGreaterEqual(actual, 0)
            self.assertLessEqual(actual, 1)
            self.assertAlmostEqual(actual, expected, places=places)
            results.append(actual)
        self.assertAlmostEqual(results[0], results[1], places=12)

    def test_axis_aligned_intersections(self):
        for center, size, expected in (
            ((0, 0, 0), (2, 2, 2), 1),
            ((1, 0, 0), (2, 2, 2), 1 / 3),
            ((0, 1, 0), (2, 2, 2), 1 / 3),
            ((0, 0, 1), (2, 2, 2), 1 / 3),
            ((1, 1, 0), (2, 2, 2), 1 / 7),
            ((1, 1, 1), (2, 2, 2), 1 / 15),
            ((0, 0, 0), (1, 1, 1), 1 / 8),
            ((0.5, 0.5, 0.5), (1, 1, 1), 1 / 8),
            ((0, 0, 0), (4, 2, 1), 1 / 3),
        ):
            with self.subTest(center=center, size=size):
                self.assert_iou(box(), box(center=center, size=size), expected)

    def test_disjoint_face_edge_and_vertex_contacts(self):
        for center in ((3, 0, 0), (0, -3, 0), (0, 0, 3), (2, 0, 0), (2, 2, 0), (2, 2, 2)):
            with self.subTest(center=center):
                self.assert_iou(box(), box(center=center), 0)

    def test_zero_volume(self):
        for size in ((0, 0, 0), (0, 2, 2), (2, 0, 2), (2, 2, 0)):
            with self.subTest(size=size):
                degenerate = box(size=size, angles=(0.31, -0.47, 0.83))
                self.assert_iou(box(), degenerate, 0)
                self.assert_iou(degenerate, degenerate, 0)

    def test_three_js_euler_xyz_and_full_side_lengths(self):
        # THREE.Vector3(1,2,3).applyEuler(new THREE.Euler(.31,-.47,.83,'XYZ')).
        geometry = CuboidGeometry.from_points(
            box(center=(10, 20, 30), size=(2, 4, 6), angles=(0.31, -0.47, 0.83))
        )
        np.testing.assert_allclose(
            geometry.offsets[-1],
            [-2.0727934486782265, 1.2828905382489628, 2.8386121936587094],
            rtol=0,
            atol=1e-14,
        )
        np.testing.assert_array_equal(geometry.center, [10, 20, 30])
        np.testing.assert_array_equal(geometry.size, [2, 4, 6])

    def test_analytic_rotated_intersections(self):
        for axis in range(3):
            angles = np.zeros(3)
            angles[axis] = pi / 4
            # Two squares rotated by 45 degrees intersect in a regular octagon.
            intersection = 16 * (sqrt(2) - 1)
            with self.subTest(axis=axis):
                self.assert_iou(box(), box(angles=angles), intersection / (16 - intersection))
                # A quarter turn exchanges the unequal horizontal side lengths.
                angles[axis] = pi / 2
                size = np.array([2, 2, 2])
                size[(axis + 1) % 3] = 4
                self.assert_iou(box(size=size), box(size=size, angles=angles), 1 / 3)

    def test_rotated_containment_and_equivalent_orientations(self):
        angles = (0.31, -0.47, 0.83)
        self.assert_iou(box(angles=angles), box(angles=angles), 1)
        self.assert_iou(box(size=(6, 6, 6)), box(size=(1, 2, 3), angles=angles), 1 / 36)
        for axis in range(3):
            rotation = np.zeros(3)
            rotation[axis] = pi
            with self.subTest(axis=axis):
                self.assert_iou(box(size=(2, 4, 6)), box(size=(2, 4, 6), angles=rotation), 1)

    def test_crossing_slabs_with_no_contained_corners(self):
        # The intersection's corners all come from edge/face intersections.
        self.assert_iou(box(size=(6, 1, 2)), box(size=(1, 6, 2)), 1 / 11)
        self.assert_iou(box(size=(6, 1, 2)), box(size=(6, 1, 2), angles=(0, 0, pi / 2)), 1 / 11)

    def test_rotated_disjoint_boxes_with_overlapping_axis_aligned_bounds(self):
        angles = (0, 0, pi / 4)
        self.assert_iou(
            box(size=(4, 0.2, 2), angles=angles),
            box(center=(-0.3, 0.3, 0), size=(4, 0.2, 2), angles=angles),
            0,
        )

    def test_thin_cuboids_and_rotated_contacts(self):
        angles = (0.31, -0.47, 0.83)
        rotation = Rotation.from_euler("XYZ", angles)
        self.assert_iou(
            box(size=(10, 0.001, 0.05), angles=angles),
            box(center=rotation.apply([5, 0, 0]), size=(10, 0.001, 0.05), angles=angles),
            1 / 3,
            places=9,
        )
        for center in ((2, 0, 0), (2, 2, 0), (2, 2, 2)):
            with self.subTest(center=center):
                self.assert_iou(
                    box(angles=angles), box(center=rotation.apply(center), angles=angles), 0
                )

    def test_near_identical_cuboids_with_faces_within_plane_tolerance(self) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557#discussion_r4805000983, example 1.
        a = box(center=(25, 62, 37), angles=(0, pi, pi), size=(37, 92, 75))
        b = box(
            center=(25, 62, 37),
            angles=(1.4276483771720738e-15, 3.1415926535897944, 3.141592653589794),
            size=(37.00000000000245, 92.0000000000011, 75.00000000000391),
        )

        self.assert_iou(a, b, 1)

    def test_near_identical_thin_cuboids(self) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557#discussion_r4805000983, example 2.
        a = box(
            center=(36.990331813962484, 69.73444992690082, 63.72045024761215),
            angles=(-0.31912286982044114, -1.0322176112491115, -0.1744377003381885),
            size=(0.011002473286381154, 17.775735202177913, 12.539884920786083),
        )
        b = box(
            center=(36.99033181328021, 69.73444992656384, 63.72045024660012),
            angles=(-0.3191228697444053, -1.0322176106283432, -0.17443770112761506),
            size=(0.011002472775818253, 17.775735200913793, 12.539884921185807),
        )
        expected = intersection_oracle(a, b)

        for scale in (1e-6, 1, 1e6):
            with self.subTest(scale=scale):
                units = np.r_[[scale] * 3, [1] * 3, [scale] * 3]
                self.assert_iou(a * units, b * units, expected, places=10)

    def test_small_offset_along_thin_cuboid_axis(self) -> None:
        angles = (0.31, -0.47, 0.83)
        thickness, offset = 1e-5, 1e-7
        center = Rotation.from_euler("XYZ", angles).apply([offset, 0, 0])
        a = box(size=(thickness, 1, 0.3), angles=angles)
        b = box(center=center, size=(thickness, 1, 0.3), angles=angles)

        # The common cross-section cancels, leaving the ratio of lengths along
        # the thin axis: overlap/union = (thickness-offset)/(thickness+offset).
        self.assert_iou(a, b, (thickness - offset) / (thickness + offset), places=9)

    def test_nearly_parallel_faces_and_small_overlap_or_gap(self):
        for angle in (1e-8, pi / 2 - 1e-8):
            a, b = box(), box(center=(0.2, 0.4, 0.6), angles=(angle, 0, angle))
            with self.subTest(angle=angle):
                self.assert_iou(a, b, intersection_oracle(a, b))
        self.assert_iou(box(), box(center=(2 + 1e-8, 0, 0)), 0)
        overlap = 1e-7
        self.assert_iou(box(), box(center=(2 - overlap, 0, 0)), overlap / (4 - overlap), places=12)

    def test_units_and_large_origins(self):
        for scale in (1e-9, 1e-6, 1, 1e6):
            for origin in (np.zeros(3), np.array([1000, -2000, 3000]) * scale):
                with self.subTest(scale=scale, origin=origin):
                    self.assert_iou(
                        box(center=origin, size=np.ones(3) * 2 * scale),
                        box(center=origin + [scale, 0, 0], size=np.ones(3) * 2 * scale),
                        1 / 3,
                    )
        self.assert_iou(box(center=(1e9, -1e9, 1e9)), box(center=(1e9 + 1, -1e9, 1e9)), 1 / 3)

    def test_independent_oracle_and_rigid_transform_and_scale_invariance(self):
        rng = np.random.default_rng(20261124)
        rotation = Rotation.from_euler("XYZ", [0.3, -0.6, 0.7])
        for case in range(40):
            a, b = (
                np.r_[rng.uniform(-1, 1, 3), rng.uniform(-pi, pi, 3), rng.uniform(0.1, 3, 3)]
                for _ in range(2)
            )
            expected = intersection_oracle(a, b)
            with self.subTest(case=case):
                self.assert_iou(a, b, expected)
                transformed = [
                    np.r_[
                        rotation.apply(points[:3]) + [4, 7, -3],
                        (rotation * Rotation.from_euler("XYZ", points[3:6])).as_euler("XYZ"),
                        points[6:],
                    ]
                    for points in (a, b)
                ]
                self.assert_iou(*transformed, expected)
                for scale in (1e-6, 1e6):
                    scaled = [
                        points * np.r_[[scale] * 3, [1] * 3, [scale] * 3] for points in transformed
                    ]
                    self.assert_iou(*scaled, expected)

    def test_invalid_geometry(self):
        for points in ([], [1, 2], [0] * 8, [0] * 10, [[0] * 9], box(size=(-1, 2, 2))):
            with self.subTest(points=points), self.assertRaises(ValueError):
                CuboidGeometry.from_points(points)
        for coordinate, invalid in itertools.product(range(9), (np.nan, np.inf, -np.inf)):
            points = box()
            points[coordinate] = invalid
            with (
                self.subTest(coordinate=coordinate, invalid=invalid),
                self.assertRaises(ValueError),
            ):
                CuboidGeometry.from_points(points)
