import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pdal

from full_resolution import HEADER_BYTES, VERTEX, prepare
from las_header import header


class FullResolutionTests(unittest.TestCase):
    def test_laz_roundtrip_preserves_all_records_and_reuses_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'test.laz'
            original = np.zeros(101, dtype=[
                ('X', 'f8'), ('Y', 'f8'), ('Z', 'f8'),
                ('Classification', 'u1'), ('Intensity', 'u2'),
            ])
            original['X'] = 600000 + np.arange(101) * .01
            original['Y'] = 5100000 + np.arange(101) * .02
            original['Z'] = 1500 + np.arange(101) * .01
            original['Classification'] = np.arange(101) % 3
            original['Intensity'] = np.arange(101) * 10
            pdal.Pipeline(json.dumps([{
                'type': 'writers.las', 'filename': str(source), 'minor_version': 4,
                'dataformat_id': 6, 'scale_x': .01, 'scale_y': .01, 'scale_z': .01,
            }]), arrays=[original]).execute()

            self.assertEqual(header(source)['count'], len(original))
            packed, info, cached = prepare(source, root / 'cache')
            self.assertFalse(cached)
            self.assertEqual(info['count'], len(original))
            points = np.fromfile(packed, dtype=VERTEX, offset=HEADER_BYTES)
            expected_xyz = np.column_stack([original[axis] for axis in ('X', 'Y', 'Z')])
            np.testing.assert_allclose(points['xyz'] + info['origin'], expected_xyz, atol=1e-6, rtol=0)
            np.testing.assert_array_equal(points['classification'], original['Classification'])
            np.testing.assert_array_equal(points['intensity'], original['Intensity'])
            self.assertEqual(prepare(source, root / 'cache'), (packed, info, True))

    def test_invalid_header(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'bad.laz'
            source.write_bytes(b'bad')
            with self.assertRaisesRegex(ValueError, 'Invalid LAS header'):
                header(source)
