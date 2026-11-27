"""Pick a displayed LiDAR return and read georeferenced camera coordinates."""
import ctypes as C
from ctypes.util import find_library
import json
import math
from pathlib import Path
import sys

import numpy as np
import pdal

from full_resolution import VERTEX


class ProjCoordinate(C.Structure):
    _fields_ = [('x', C.c_double), ('y', C.c_double),
                ('z', C.c_double), ('time', C.c_double)]


class TileCoordinates:
    def __init__(self, source, info):
        self.origin = np.array(info['origin'], dtype=float)
        self.transform = None
        self.context = None
        self.error = None
        self.vertical = 'source Z'
        try:
            srs = pdal.Pipeline(json.dumps([{
                'type': 'readers.las', 'filename': str(source)
            }])).quickinfo['readers.las']['srs']
            horizontal = srs.get('horizontal')
            if not horizontal:
                self.error = 'Tile has no horizontal CRS'
                return
            units = srs.get('units', {})
            unit = units.get('vertical') or (units.get('horizontal') if not srs.get('isgeographic') else '')
            unit = {'meter': 'm', 'metre': 'm', 'foot': 'ft', 'US survey foot': 'US ft'}.get(unit, unit)
            vertical_wkt = srs.get('vertical', '')
            datum = 'NAVD88' if 'NAVD88' in vertical_wkt else 'source Z'
            self.vertical = ' '.join(value for value in (unit, datum) if value)
            library = find_library('proj')
            if not library:
                self.error = 'PROJ library unavailable'
                return
            self.proj = C.CDLL(library)
            for name, result, args in [
                ('proj_context_create', C.c_void_p, []),
                ('proj_context_destroy', None, [C.c_void_p]),
                ('proj_context_set_database_path', C.c_int, [C.c_void_p, C.c_char_p, C.c_void_p, C.c_void_p]),
                ('proj_create_crs_to_crs', C.c_void_p, [C.c_void_p, C.c_char_p, C.c_char_p, C.c_void_p]),
                ('proj_normalize_for_visualization', C.c_void_p, [C.c_void_p, C.c_void_p]),
                ('proj_trans', ProjCoordinate, [C.c_void_p, C.c_int, ProjCoordinate]),
                ('proj_destroy', None, [C.c_void_p]),
            ]:
                function = getattr(self.proj, name)
                function.restype, function.argtypes = result, args
            self.context = self.proj.proj_context_create()
            for directory in (Path(sys.prefix) / 'share/proj', Path('/usr/share/proj')):
                database = directory / 'proj.db'
                if database.is_file() and self.proj.proj_context_set_database_path(
                        self.context, bytes(database), None, None):
                    break
            raw = self.proj.proj_create_crs_to_crs(self.context, horizontal.encode(), b'EPSG:4326', None)
            if raw:
                try:
                    self.transform = self.proj.proj_normalize_for_visualization(self.context, raw)
                finally:
                    self.proj.proj_destroy(raw)
            if not self.transform:
                self.error = 'Could not transform tile CRS'
        except (KeyError, AttributeError, OSError, RuntimeError, TypeError):
            self.error = 'Tile CRS could not be read'

    def close(self):
        if self.transform:
            self.proj.proj_destroy(self.transform)
            self.transform = None
        if self.context:
            self.proj.proj_context_destroy(self.context)
            self.context = None

    def lonlat(self, xyz):
        if not self.transform:
            return None
        x, y = xyz[:2] + self.origin[:2]
        result = self.proj.proj_trans(self.transform, 1, ProjCoordinate(x, y, 0, 0))
        if math.isfinite(result.x) and math.isfinite(result.y):
            return result.x, result.y
        return None

    def location(self, xyz):
        lonlat = self.lonlat(xyz)
        if lonlat is None:
            return self.error or 'Outside CRS coverage'
        lon, lat = lonlat
        return f'{lat:.7f}°, {lon:.7f}°'

    def elevation(self, xyz):
        return f'{xyz[2] + self.origin[2]:,.2f} {self.vertical}'

    def azimuth(self, eye, forward, step):
        start = self.lonlat(eye)
        end = self.lonlat(eye + forward * step)
        if start is None or end is None:
            angle = round(math.degrees(math.atan2(forward[0], forward[1])), 1) % 360
            return f'{angle:05.1f}° grid'
        lon1, lat1 = map(math.radians, start)
        lon2, lat2 = map(math.radians, end)
        delta = lon2 - lon1
        angle = math.degrees(math.atan2(
            math.sin(delta) * math.cos(lat2),
            math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(delta),
        )) % 360
        return f'{round(angle, 1) % 360:05.1f}° true'


class PointPicker:
    def __init__(self, packed, info, blocks, classes):
        self.points = np.memmap(packed, mode='r', dtype=VERTEX, shape=(info['count'],))
        self.blocks = blocks
        self.classes = frozenset(classes)

    def pick(self, matrix, size, pixel, hidden, point_size, center=False):
        if self.classes <= hidden:
            return None
        width, height = size
        x, y = pixel
        clip_x, clip_y = 2 * x / width - 1, 1 - 2 * y / height
        hidden_mask = np.zeros(256, dtype=bool)
        if hidden:
            hidden_mask[list(hidden)] = True

        # Hover keeps the frontmost return when the cursor hits a point sprite.
        if not center:
            radius = max(0.5, point_size / 2)
            narrowed = matrix.copy()
            narrowed[:, :2] -= matrix[:, 3:4] * (clip_x, clip_y)
            narrowed[:, :2] *= (width/(2*radius), height/(2*radius))
            ranges = ((0, start, count) for start, count in self.blocks.visible_ranges(narrowed))
            hit = self.pick_ranges(matrix, size, pixel, hidden_mask, ranges, radius)
            if hit is not None:
                return hit

        ranges = self.blocks.nearest_screen_ranges(matrix, size, pixel)
        return self.pick_ranges(matrix, size, pixel, hidden_mask, ranges)

    def pick_ranges(self, matrix, size, pixel, hidden_mask, ranges, radius=None):
        width, height = size
        x, y = pixel
        best = None
        for limit, start, count in ranges:
            if radius is None and best is not None and limit > best[0][0]:
                break
            for offset in range(start, start + count, 250_000):
                records = self.points[offset:min(offset + 250_000, start + count)]
                xyz = records['xyz']
                w = xyz @ matrix[:3, 3] + matrix[3, 3]
                divisor = np.where(w > 0, w, 1)
                px = ((xyz @ matrix[:3, 0] + matrix[3, 0]) / divisor + 1) * (width / 2)
                py = (1 - (xyz @ matrix[:3, 1] + matrix[3, 1]) / divisor) * (height / 2)
                keep = ((w > 0) & (px >= 0) & (px <= width) & (py >= 0) & (py <= height)
                        & ~hidden_mask[records['classification']])
                dx, dy = px - x, py - y
                if radius is not None:
                    keep &= (np.abs(dx) <= radius) & (np.abs(dy) <= radius)
                selected = xyz[keep]
                if not len(selected):
                    continue
                depth = (selected @ matrix[:3, 2] + matrix[3, 2]) / w[keep]
                distance = dx[keep]**2 + dy[keep]**2
                primary, secondary = (distance, depth) if radius is None else (depth, distance)
                primary[np.abs(depth) > 1] = np.inf
                nearest = primary.min()
                if not np.isfinite(nearest):
                    continue
                ties = np.flatnonzero(primary == nearest)
                index = ties[np.argmin(secondary[ties])]
                rank = primary[index], secondary[index]
                if best is None or rank < best[0]:
                    best = rank, selected[index].astype(float)
        return None if best is None else best[1]
