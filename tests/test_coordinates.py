from pathlib import Path
import tempfile
import unittest

import numpy as np

from coordinates import PointPicker
from full_resolution import VERTEX
from spatial_tiles import Blocks


class PointPickerTests(unittest.TestCase):
    def test_frontmost_hover_and_nearest_center_with_hidden_classes(self):
        points = np.zeros(5, dtype=VERTEX)
        points['xyz'] = [(0, 0, .3), (.006, 0, -.3), (.1, 0, 0),
                         (0, 0, -1.1), (.75, .75, .25)]
        points['classification'] = [1, 2, 1, 2, 255]
        camera = np.eye(4, dtype=np.float32)
        blocks = Blocks(np.array([0, len(points)]),
                        points['xyz'].min(axis=0)[None], points['xyz'].max(axis=0)[None])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'points.bin'
            points.tofile(path)
            picker = PointPicker(path, {'count': len(points)}, blocks, [1, 2, 255])
            def pick(pixel=(50, 50), hidden=frozenset(), center=False):
                return picker.pick(camera, (100, 100), pixel, hidden, 1, center)
            np.testing.assert_allclose(pick(), points['xyz'][1])
            np.testing.assert_allclose(pick(center=True), points['xyz'][0])
            np.testing.assert_allclose(pick(hidden={2}), points['xyz'][0])
            np.testing.assert_allclose(pick(pixel=(53, 51), center=True), points['xyz'][2])
            # The nearer point in screen space wins over the frontmost point in a gap.
            np.testing.assert_allclose(pick(pixel=(53, 50)), points['xyz'][2])
            np.testing.assert_allclose(pick(pixel=(5, 5)), points['xyz'][0])
            # When the closest class is hidden, the closest remaining class wins.
            np.testing.assert_allclose(pick(pixel=(87, 14), hidden={255}), points['xyz'][2])
            self.assertIsNone(pick(hidden={1, 2, 255}, center=True))

    def test_perspective_picker_uses_depth_and_excludes_points_behind_camera(self):
        from native_viewer import Camera

        points = np.zeros(3, dtype=VERTEX)
        # Both first returns project to the same cursor. The last is behind the eye.
        points['xyz'] = [(15, 0, 0), (7.5, 0, 50), (-3, 0, 120)]
        camera = Camera({'bounds': [-50, -50, 0, 50, 50, 120]}, 1)
        camera.fit(1, top=True)
        camera.position[:] = [0, 0, 100]
        blocks = Blocks(np.array([0, len(points)]),
                        points['xyz'].min(axis=0)[None], points['xyz'].max(axis=0)[None])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'points.bin'
            points.tofile(path)
            picker = PointPicker(path, {'count': len(points)}, blocks, [0])
            picked = picker.pick(camera.matrix(1), (200, 200), (115, 100), set(), 1)
            np.testing.assert_allclose(picked, points['xyz'][1])

    def test_indexed_fallback_matches_exhaustive_screen_distance(self):
        from native_viewer import Camera

        rng = np.random.default_rng(30)
        points = np.zeros(900, dtype=VERTEX)
        points['xyz'] = rng.uniform([-50, -50, -10], [50, 50, 10], (len(points), 3))
        points['classification'] = rng.integers(0, 3, len(points))
        points.sort(order='xyz')
        groups = points['xyz'].reshape(30, 30, 3)
        blocks = Blocks(np.arange(0, 901, 30), groups.min(axis=1), groups.max(axis=1))
        camera = Camera({'bounds': [-50, -50, -10, 50, 50, 10]}, 1.6)
        camera.fit(1.6, top=True)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'points.bin'
            points.tofile(path)
            picker = PointPicker(path, {'count': len(points)}, blocks, [0, 1, 2])
            for position in [(0, 0, 200), (7, -6, 7)]:
                camera.position[:] = position
                matrix = camera.matrix(1.6)
                for pixel in [(0, 0), (160, 100), (319, 199)]:
                    hidden = np.zeros(256, dtype=bool)
                    hidden[2] = True
                    reference = picker.pick_ranges(matrix, (320, 200), pixel, hidden,
                                                   [(0, 0, len(points))])
                    picked = picker.pick(matrix, (320, 200), pixel, {2}, 1, center=True)
                    np.testing.assert_array_equal(picked, reference)
