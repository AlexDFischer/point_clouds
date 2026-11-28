from pathlib import Path
import unittest

from viewer.viewer_config import SIDEBAR_SECTIONS, default_tile, mesh_settings, sidebar_sections


class ViewerConfigTests(unittest.TestCase):
    def test_default_tile_paths(self):
        config = Path('/viewer/settings.yaml')
        for path, expected in [('clouds/tile.laz', '/viewer/clouds/tile.laz'),
                               ('/data/tile.las', '/data/tile.las')]:
            with self.subTest(path=path):
                self.assertEqual(default_tile({'default_point_cloud': path}, config), Path(expected))

    def test_default_tile_requires_nonempty_path(self):
        for value in (None, '', '  ', 42):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'default_point_cloud'):
                default_tile({'default_point_cloud': value}, Path('/viewer/settings.yaml'))

    def test_sidebar_order_and_expansion(self):
        config = Path('/viewer/settings.yaml')
        self.assertEqual(sidebar_sections({}, config), tuple((name, True) for name in SIDEBAR_SECTIONS))
        entries = [{'section': 'navigation', 'expanded': False}, {'section': 'coordinates'}]
        self.assertEqual(sidebar_sections({'sidebar_sections': entries}, config), (
            ('navigation', False), ('coordinates', True), ('classifications', True),
            ('tile_overview', True), ('jump_to_point', True), ('selected_point', True),
            ('triangulation', True),
        ))

    def test_invalid_sidebar_configuration(self):
        config = Path('/viewer/settings.yaml')
        entry = {'section': 'navigation'}
        for entries in ({}, ['navigation'], [{'section': 'unknown'}], [entry, entry],
                        [{'section': 'navigation', 'expanded': 'false'}]):
            with self.subTest(entries=entries), self.assertRaisesRegex(ValueError, 'sidebar section|sidebar_sections'):
                sidebar_sections({'sidebar_sections': entries}, config)

    def test_triangulation_thresholds(self):
        settings = mesh_settings({'triangulation': {'max_edge_length': 1}}, 'settings.yaml')
        self.assertEqual(settings, {'max_edge_length': 1., 'edge_spacing_ratio': 1.8, 'spacing_neighbors': 6})
        for value in ({'max_edge_length': 0}, {'edge_spacing_ratio': .5}, {'spacing_neighbors': True}):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'triangulation'):
                mesh_settings({'triangulation': value}, 'settings.yaml')
