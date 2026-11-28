from importlib.util import find_spec
from pathlib import Path
import tempfile
import unittest

import numpy as np

from viewer.full_resolution import HEADER_BYTES, VERTEX
from viewer.spatial_tiles import prepare_spatial
from viewer.triangulation import build_mesh, cached_mesh
from viewer.viewer_config import MESH_DEFAULTS


@unittest.skipUnless(find_spec('scipy'), 'SciPy is required for triangulation')
class TriangulationTests(unittest.TestCase):
    def prepare(self, folder, xyz):
        source = Path(folder) / 'source.bin'
        points = np.zeros(len(xyz), dtype=VERTEX)
        points['xyz'] = xyz
        points['classification'] = np.arange(len(points)) % 32
        with source.open('wb') as output:
            output.write(bytes(HEADER_BYTES))
            points.tofile(output)
        info = dict(count=len(points), origin=[0, 0, 0],
                    bounds=np.r_[np.min(xyz, axis=0), np.max(xyz, axis=0)].tolist())
        vertices, _, _ = prepare_spatial(source, info)
        return vertices, info

    def test_full_grid_has_no_missing_or_duplicate_faces_at_chunk_boundaries(self):
        x, y = np.meshgrid(np.arange(35), np.arange(35))
        points = np.column_stack((x.ravel(), y.ravel(), np.zeros(x.size)))
        with tempfile.TemporaryDirectory() as folder:
            vertices, info = self.prepare(folder, points)
            path, count = build_mesh(vertices, info, MESH_DEFAULTS)
            self.assertEqual(count, 2 * 34**2)
            faces = np.fromfile(path, dtype='<u4').reshape(-1, 3)
            self.assertEqual(len(np.unique(np.sort(faces, axis=1), axis=0)), count)
            self.assertEqual(cached_mesh(path)[0], count)
            self.assertEqual(build_mesh(vertices, info, MESH_DEFAULTS), (path, count))
            serial_index = cached_mesh(path)
            path.unlink()
            path.with_suffix('.npz').unlink()
            self.assertEqual(build_mesh(vertices, info, MESH_DEFAULTS, workers=4), (path, count))
            np.testing.assert_array_equal(np.fromfile(path, dtype='<u4').reshape(-1, 3), faces)
            for parallel, serial in zip(cached_mesh(path)[1:], serial_index[1:]):
                np.testing.assert_array_equal(parallel, serial)

    def test_gap_filter_and_duplicate_xy_ignore_classes(self):
        x, y = np.meshgrid(np.r_[np.arange(10), np.arange(13, 23)], np.arange(8))
        points = np.column_stack((x.ravel(), y.ravel(), np.zeros(x.size)))
        points = np.vstack((points, [2, 2, 30]))
        with tempfile.TemporaryDirectory() as folder:
            vertices, info = self.prepare(folder, points)
            settings = {**MESH_DEFAULTS, 'max_edge_length': 4.}
            path, count = build_mesh(vertices, info, settings)
            self.assertGreater(count, 0)
            faces = np.fromfile(path, dtype='<u4').reshape(-1, 3)
            packed = np.fromfile(vertices, dtype=VERTEX)
            xyz = packed['xyz'][faces]
            self.assertTrue((xyz[:, :, 2] == 0).all())
            self.assertTrue(np.all(np.ptp(xyz[:, :, 0], axis=1) <= 1))
            self.assertGreater(len(np.unique(packed['classification'][faces])), 2)
