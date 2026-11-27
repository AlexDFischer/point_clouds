from pathlib import Path
import tempfile
import unittest

import numpy as np

from full_resolution import HEADER_BYTES, VERTEX
from native_viewer import Camera
from spatial_tiles import prepare_spatial


class SpatialTileTests(unittest.TestCase):
    def test_packed_records_and_culling_at_different_views(self):
        rng = np.random.default_rng(14)
        source = np.zeros(12000, dtype=VERTEX)
        source['xyz'] = rng.uniform([-500, -500, -40], [500, 500, 40], (len(source), 3))
        source['xyz'][:7] = [[-500, -500, -40], [500, 500, 40], [0, 0, 0],
                             [0, 31.25, 2], [31.25, 0, 3], [500, 0, 0], [0, 500, 0]]
        source['intensity'] = np.arange(len(source))
        source['classification'] = rng.integers(0, 256, len(source))
        info = dict(count=len(source), bounds=[-500, -500, -40, 500, 500, 40], origin=[0, 0, 0])
        with tempfile.TemporaryDirectory() as directory:
            packed = Path(directory) / 'tile.bin'
            packed.write_bytes(bytes(HEADER_BYTES) + source.tobytes())
            path, blocks, reused = prepare_spatial(packed, info)
            self.assertFalse(reused)
            reordered = np.fromfile(path, dtype=VERTEX)
            np.testing.assert_array_equal(np.sort(reordered, order='intensity'), source)
            self.assertTrue(prepare_spatial(packed, info)[2])

            aspect = 1.6
            camera = Camera(info, aspect)
            self.assertEqual(blocks.visible_ranges(camera.matrix(aspect)), [(0, len(source))])
            for yaw, pitch, target in [(0.1, .85, [0, 0, 0]),
                                        (2, 1.57, [490, 490, 40]),
                                        (-2, -.35, [-499, 120, -40])]:
                camera.yaw, camera.pitch = yaw, pitch
                camera.position = camera.axes()[2] * 95 + target
                matrix = camera.matrix(aspect)
                clip = reordered['xyz'] @ matrix[:3] + matrix[3]
                in_view = np.max(np.abs(clip[:, :3]), axis=1) <= clip[:, 3]
                submitted = np.zeros(len(source), dtype=bool)
                for offset, count in blocks.visible_ranges(matrix):
                    submitted[offset:offset+count] = True
                self.assertTrue(in_view.any())
                self.assertTrue(submitted[in_view].all())
                self.assertLess(submitted.sum(), len(source)//2)
