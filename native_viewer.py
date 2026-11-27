"""Linux OpenGL benchmark with one full-resolution tile resident in a vertex buffer."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes as C
from ctypes.util import find_library
import math
import os
from pathlib import Path
import resource
import struct
import sys
from threading import Event
from time import perf_counter, sleep

import numpy as np

from coordinates import PointPicker, TileCoordinates
from full_resolution import VERTEX, prepare
from spatial_tiles import prepare_spatial
from lidar_classes import PALETTE, class_label, format_share
from minimap import overview_frame, view_footprint
from native_menu import FileMenu, choose_point_cloud, point_cloud_path

ROOT = Path(__file__).resolve().parent
DEFAULT_TILE = ROOT / 'point_clouds/USGS_LPC_NM_SouthEast_2018_D19_13S_ER_29500_49000.laz'

# Only the SDL functions needed to create a window, context, and handle input.
def init_sdl(hidden):
    library = find_library('SDL2-2.0')
    if not library:
        raise RuntimeError('SDL2 runtime library is required')
    sdl = C.CDLL(library)
    for name, result, args in [
        ('Init', C.c_int, [C.c_uint]),
        ('GetError', C.c_char_p, []),
        ('GL_SetAttribute', C.c_int, [C.c_int, C.c_int]),
        ('CreateWindow', C.c_void_p, [C.c_char_p, C.c_int, C.c_int, C.c_int, C.c_int, C.c_uint]),
        ('GL_CreateContext', C.c_void_p, [C.c_void_p]),
        ('GL_GetProcAddress', C.c_void_p, [C.c_char_p]),
        ('GL_GetDrawableSize', None, [C.c_void_p, C.c_void_p, C.c_void_p]),
        ('GL_SetSwapInterval', C.c_int, [C.c_int]),
        ('GL_SwapWindow', None, [C.c_void_p]),
        ('SetWindowMinimumSize', None, [C.c_void_p, C.c_int, C.c_int]),
        ('GetMouseFocus', C.c_void_p, []),
        ('GetMouseState', C.c_uint, [C.c_void_p, C.c_void_p]),
        ('GetKeyboardState', C.POINTER(C.c_uint8), [C.c_void_p]),
        ('SetWindowTitle', None, [C.c_void_p, C.c_char_p]),
        ('PollEvent', C.c_int, [C.c_void_p]),
        ('GL_DeleteContext', None, [C.c_void_p]),
        ('DestroyWindow', None, [C.c_void_p]),
        ('Quit', None, []),
    ]:
        fn = getattr(sdl, 'SDL_' + name)
        fn.restype, fn.argtypes = result, args
    if sdl.SDL_Init(0x20):
        raise RuntimeError(sdl.SDL_GetError().decode())
    # Double buffer, 24-bit depth buffer, desktop OpenGL 2.1 or newer.
    for attribute, value in [(5, 1), (6, 24), (17, 2), (18, 1)]:
        sdl.SDL_GL_SetAttribute(attribute, value)
    window = sdl.SDL_CreateWindow(b'Terrain | Full resolution', 0x2fff0000, 0x2fff0000,
                                  1280, 800, 0x02 | 0x20 | (0x08 if hidden else 0))
    context = sdl.SDL_GL_CreateContext(window) if window else None
    if not context:
        error = sdl.SDL_GetError().decode()
        sdl.SDL_Quit()
        raise RuntimeError(error)
    sdl.SDL_SetWindowMinimumSize(window, 600, 750 + FileMenu.HEIGHT)
    sdl.SDL_GL_SetSwapInterval(int(not hidden))
    return sdl, window, context


VERTEX_SHADER = b'''#version 120
attribute vec3 xyz;
attribute float intensity;
attribute float classification;
uniform mat4 camera;
uniform vec2 elevation;
uniform float intensityMax;
uniform int mode;
uniform int filterClasses;
uniform sampler2D classPalette;
varying vec3 color;

void main() {
    gl_Position = camera * vec4(xyz, 1.0);
    vec4 entry;
    if (mode == 1 || filterClasses != 0)
        entry = texture2D(classPalette, vec2((classification + 0.5) / 256.0, 0.5));
    if (filterClasses != 0 && entry.a < 0.5) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
        return;
    }
    float t = clamp((xyz.z - elevation.x) / max(elevation.y - elevation.x, 0.001), 0.0, 1.0);
    color = mix(vec3(0.18, 0.36, 0.52), vec3(1.0, 0.86, 0.62), t);
    if (mode == 1)
        color = entry.rgb;
    if (mode == 2)
        color = vec3(0.2 + 0.8 * sqrt(clamp(intensity / intensityMax, 0.0, 1.0)));
}
'''
FRAGMENT_SHADER = b'''#version 120
varying vec3 color;
void main() { gl_FragColor = vec4(color, 1.0); }
'''


class Renderer:
    def __init__(self, lookup):
        u, i, f, p, s = C.c_uint, C.c_int, C.c_float, C.c_void_p, C.c_char_p
        for name, result, args in [
            ('GetString', s, [u]), ('GetError', u, []), ('Finish', None, []),
            ('CreateShader', u, [u]), ('ShaderSource', None, [u, i, p, p]),
            ('CompileShader', None, [u]), ('GetShaderiv', None, [u, u, p]),
            ('GetShaderInfoLog', None, [u, i, p, p]), ('DeleteShader', None, [u]),
            ('CreateProgram', u, []), ('AttachShader', None, [u, u]), ('LinkProgram', None, [u]),
            ('GetProgramiv', None, [u, u, p]), ('GetProgramInfoLog', None, [u, i, p, p]),
            ('UseProgram', None, [u]), ('GetAttribLocation', i, [u,s]),
            ('GetUniformLocation', i, [u,s]), ('Uniform1i', None, [i,i]),
            ('Uniform1f', None, [i,f]), ('Uniform2f', None, [i,f,f]),
            ('UniformMatrix4fv', None, [i,i,C.c_ubyte,p]),
            ('GenBuffers', None, [i,p]), ('DeleteBuffers', None, [i,p]), ('BindBuffer', None, [u,u]),
            ('BufferData', None, [u,C.c_ssize_t,p,u]),
            ('BufferSubData', None, [u,C.c_ssize_t,C.c_ssize_t,p]),
            ('EnableVertexAttribArray', None, [u]),
            ('VertexAttribPointer', None, [u,i,u,C.c_ubyte,i,p]),
            ('Viewport', None, [i,i,i,i]), ('ClearColor', None, [f,f,f,f]),
            ('Clear', None, [u]), ('Enable', None, [u]), ('DrawArrays', None, [u,i,i]),
            ('Disable', None, [u]), ('BlendFunc', None, [u,u]), ('GenTextures', None, [i,p]),
            ('ActiveTexture', None, [u]), ('BindTexture', None, [u,u]), ('TexParameteri', None, [u,u,i]),
            ('CopyTexSubImage2D', None, [u,i,i,i,i,i,i,i]),
            ('TexImage2D', None, [u,i,i,i,i,i,u,u,p]),
            ('TexSubImage2D', None, [u,i,i,i,i,i,u,u,p]),
            ('Begin', None, [u]), ('End', None, []),
            ('Color3f', None, [f,f,f]),
            ('TexCoord2f', None, [f,f]), ('Vertex2f', None, [f,f]),
            ('PointSize', None, [f]), ('ReadPixels', None, [i,i,i,i,u,u,p]),
        ]:
            address = lookup(('gl' + name).encode())
            if not address:
                raise RuntimeError(f'OpenGL function gl{name} unavailable')
            setattr(self, name, C.CFUNCTYPE(result, *args)(address))

        program = self.CreateProgram()
        shaders = []
        for kind, code in [(0x8b31, VERTEX_SHADER), (0x8b30, FRAGMENT_SHADER)]:
            shader = self.CreateShader(kind)
            source = C.c_char_p(code)
            self.ShaderSource(shader, 1, C.byref(source), None)
            self.CompileShader(shader)
            self.check_status(shader, self.GetShaderiv, self.GetShaderInfoLog, 0x8b81)
            self.AttachShader(program, shader)
            shaders.append(shader)
        self.LinkProgram(program)
        self.check_status(program, self.GetProgramiv, self.GetProgramInfoLog, 0x8b82)
        for shader in shaders:
            self.DeleteShader(shader)
        self.program = program
        self.UseProgram(program)
        self.uniforms = {key: self.GetUniformLocation(program, key.encode()) for key in
                         ('camera', 'elevation', 'intensityMax', 'mode', 'filterClasses', 'classPalette')}
        self.attributes = [(self.GetAttribLocation(program, name), size, kind, offset)
                           for name, size, kind, offset in
                           [(b'xyz', 3, 0x1406, 0), (b'intensity', 1, 0x1403, 12),
                            (b'classification', 1, 0x1401, 14)]]
        self.Enable(0x0b71)
        self.ClearColor(0.035, 0.06, 0.085, 1.0)
        self.count = 0
        self.buffer = C.c_uint()
        self.class_counts = np.zeros(256, dtype=np.int64)

        self.palette = C.c_uint()
        self.GenTextures(1, C.byref(self.palette))
        self.ActiveTexture(0x84c1)  # GL_TEXTURE1, separate from the sidebar
        self.BindTexture(0x0de1, self.palette)
        self.TexParameteri(0x0de1, 0x2801, 0x2600)
        self.TexParameteri(0x0de1, 0x2800, 0x2600)
        self.TexImage2D(0x0de1, 0, 0x1908, 256, 1, 0, 0x1908, 0x1401, PALETTE)
        self.Uniform1i(self.uniforms['classPalette'], 1)
        self.ActiveTexture(0x84c0)
        self.check_error('classification palette upload')

    @staticmethod
    def check_status(obj, get_status, get_log, field):
        status = C.c_int()
        get_status(obj, field, C.byref(status))
        if not status.value:
            log = C.create_string_buffer(8192)
            get_log(obj, len(log), None, log)
            raise RuntimeError(log.value.decode(errors='replace'))

    def check_error(self, stage):
        error = self.GetError()
        if error:
            raise RuntimeError(f'OpenGL error 0x{error:04x} during {stage}')

    def upload(self, path, info, blocks, count_classes=False):
        count = info['count']
        if count > 2**31 - 1:
            raise ValueError('Tile exceeds the OpenGL vertex count limit')
        points = np.memmap(path, mode='r', dtype=VERTEX, shape=(count,))
        buffer = C.c_uint()
        self.GenBuffers(1, C.byref(buffer))
        class_counts = np.zeros(256, dtype=np.int64)
        try:
            self.BindBuffer(0x8892, buffer)
            self.BufferData(0x8892, points.nbytes, None, 0x88e4)
            self.check_error('vertex buffer allocation')
            chunk_bytes = 32 * 1024**2
            for offset in range(0, points.nbytes, chunk_bytes):
                self.BufferSubData(0x8892, offset, min(chunk_bytes, points.nbytes - offset),
                                   points.ctypes.data + offset)
                if count_classes:
                    batch = points[offset // VERTEX.itemsize:(offset + chunk_bytes) // VERTEX.itemsize]
                    class_counts += np.bincount(batch['classification'], minlength=256)
            self.Finish()
            self.check_error('full tile upload')
        except Exception:
            self.DeleteBuffers(1, C.byref(buffer))
            self.BindBuffer(0x8892, self.buffer)
            raise
        for location, size, kind, offset in self.attributes:
            self.EnableVertexAttribArray(location)
            self.VertexAttribPointer(location, size, kind, 0, VERTEX.itemsize, C.c_void_p(offset))
        self.Uniform2f(self.uniforms['elevation'], info['bounds'][2] - info['origin'][2],
                       info['bounds'][5] - info['origin'][2])
        self.Uniform1f(self.uniforms['intensityMax'], info['intensity_max'])
        self.DeleteBuffers(1, C.byref(self.buffer))
        self.buffer = buffer
        self.class_counts = class_counts
        self.count = count
        self.blocks = blocks

    def set_hidden_classes(self, hidden):
        entries = bytearray(PALETTE)
        for code in hidden:
            entries[4 * code + 3] = 0
        self.ActiveTexture(0x84c1)
        self.BindTexture(0x0de1, self.palette)
        self.TexSubImage2D(0x0de1, 0, 0, 0, 256, 1, 0x1908, 0x1401, bytes(entries))
        self.ActiveTexture(0x84c0)
        self.Uniform1i(self.uniforms['filterClasses'], bool(hidden))
        self.check_error('classification visibility update')

    def draw(self, width, height, camera, mode=0, point_size=1):
        self.Viewport(0, 0, width, height)
        self.Clear(0x4000 | 0x0100)
        if self.count:
            self.UniformMatrix4fv(self.uniforms['camera'], 1, 0, camera.ctypes.data)
            self.Uniform1i(self.uniforms['mode'], mode)
            self.PointSize(point_size)
            ranges = self.blocks.visible_ranges(camera)
            for first, count in ranges:
                self.DrawArrays(0, first, count)
            return sum(count for _, count in ranges)
        return 0


    def textured_quad(self, top_down):
        self.Enable(0x0de1)  # GL_TEXTURE_2D
        bottom, top = (1, 0) if top_down else (0, 1)
        self.Begin(0x0005)  # GL_TRIANGLE_STRIP
        for u, v, x, y in [(0, bottom, -1, -1), (1, bottom, 1, -1),
                          (0, top, -1, 1), (1, top, 1, 1)]:
            self.TexCoord2f(u, v)
            self.Vertex2f(x, y)
        self.End()
        self.Disable(0x0de1)


class TerrainFrame:
    """Keep the last terrain frame on the GPU for pointer-only sidebar updates."""
    def __init__(self, renderer):
        self.texture = C.c_uint()
        renderer.GenTextures(1, C.byref(self.texture))
        self.size = None

    def capture(self, renderer, width, height):
        renderer.BindTexture(0x0de1, self.texture)
        if self.size != (width, height):
            renderer.TexParameteri(0x0de1, 0x2801, 0x2600)
            renderer.TexParameteri(0x0de1, 0x2800, 0x2600)
            renderer.TexImage2D(0x0de1, 0, 0x1908, width, height, 0, 0x1908, 0x1401, None)
            self.size = width, height
        renderer.CopyTexSubImage2D(0x0de1, 0, 0, 0, 0, 0, width, height)

    def restore(self, renderer):
        renderer.Viewport(0, 0, *self.size)
        renderer.BindTexture(0x0de1, self.texture)
        renderer.UseProgram(0)
        renderer.Disable(0x0b71)
        renderer.textured_quad(top_down=False)
        renderer.Enable(0x0b71)
        renderer.UseProgram(renderer.program)


class ControlsSidebar:
    WIDTH = 360
    ROW_TOP = 72
    ROW_HEIGHT = 23
    NAV_HEIGHT = 292
    MAP_HEIGHT = 166
    COORD_HEIGHT = 170
    MAP_SIZE = 126

    def __init__(self, renderer):
        try:
            from PIL import Image, ImageDraw, ImageFont
        except ImportError as error:
            raise RuntimeError('The controls sidebar requires Pillow in the viewer Python environment') from error
        self.image = Image
        self.image_draw = ImageDraw
        self.heading = ImageFont.load_default(size=22)
        self.label = ImageFont.load_default(size=15)
        self.texture = C.c_uint()
        renderer.GenTextures(1, C.byref(self.texture))
        self.set_tile(renderer)

    def set_tile(self, renderer):
        self.rows = [(int(code), int(renderer.class_counts[code]))
                     for code in np.flatnonzero(renderer.class_counts)]
        self.total = renderer.count
        self.hidden = set()
        self.before_ground_only = None
        self.scroll = 0
        self.rendered_state = None

    def visible_rows(self, height):
        return max(1, (height - self.NAV_HEIGHT - self.MAP_HEIGHT - self.COORD_HEIGHT - 83) // self.ROW_HEIGHT)

    def scroll_legend(self, delta, height):
        latest = self.scroll
        limit = max(0, len(self.rows) - self.visible_rows(height))
        self.scroll = min(limit, max(0, self.scroll - delta * 3))
        return latest != self.scroll

    def toggle_row(self, x, y, height):
        if not 18 <= x < self.WIDTH - 18 or y < self.ROW_TOP:
            return False
        row = (y - self.ROW_TOP) // self.ROW_HEIGHT
        if row >= min(self.visible_rows(height), len(self.rows) - self.scroll):
            return False
        code, _ = self.rows[self.scroll + row]
        self.hidden.symmetric_difference_update({code})
        self.before_ground_only = None
        return True

    def toggle_ground_only(self):
        if self.before_ground_only is None:
            self.before_ground_only = self.hidden
            self.hidden = {code for code, _ in self.rows if code != 2}
        else:
            self.hidden = self.before_ground_only
            self.before_ground_only = None

    def draw(self, renderer, x, height, mode, matrix, extents, coordinates, vantage_xy):
        texture_target = 0x0de1  # GL_TEXTURE_2D
        renderer.BindTexture(texture_target, self.texture)
        visible = self.visible_rows(height)
        self.scroll = min(self.scroll, max(0, len(self.rows) - visible))
        state = (height, self.scroll, mode, frozenset(self.hidden),
                 self.before_ground_only is not None, coordinates)
        if self.rendered_state != state:
            image = self.image.new('RGBA', (self.WIDTH, height), '#111b22')
            draw = self.image_draw.Draw(image)
            draw.line((0, 0, 0, height), fill='#31434b')
            draw.text((18, 16), 'Classifications', font=self.heading, fill='#a8e1c5')
            display = ('Elevation', 'Classification', 'Intensity')[mode]
            if self.before_ground_only is not None:
                display += ' · Ground only'
            draw.text((18, 47), display, font=self.label, fill='#a0b3bc')
            draw.text((280, 47), 'Points', anchor='ra', font=self.label, fill='#a0b3bc')
            draw.text((342, 47), '% of tile', anchor='ra', font=self.label, fill='#a0b3bc')
            rows = self.rows[self.scroll:self.scroll+visible]
            for row, (code, count) in enumerate(rows):
                y = self.ROW_TOP + row * self.ROW_HEIGHT
                checked = code not in self.hidden
                draw.rounded_rectangle((18, y+2, 32, y+16), radius=3, outline='#a8e1c5',
                                       fill='#a8e1c5' if checked else None)
                if checked:
                    draw.line([(21, y+9), (24, y+12), (29, y+6)], fill='#111b22', width=2)
                rgb = tuple(PALETTE[4*code:4*code+3])
                draw.rounded_rectangle((42, y+3, 54, y+15), radius=3, fill=rgb)
                draw.text((63, y), class_label(code), font=self.label,
                          fill='#d8e4e9' if checked else '#a0b3bc')
                draw.text((280, y), f'{count:,}', anchor='ra', font=self.label, fill='#d8e4e9')
                draw.text((342, y), format_share(count, self.total), anchor='ra',
                          font=self.label, fill='#d8e4e9')
            divider = 76 + len(rows) * self.ROW_HEIGHT
            if visible < len(self.rows):
                draw.text((18, divider), f'Scroll for more · {self.scroll+1}–{self.scroll+len(rows)} of {len(self.rows)}',
                          font=self.label, fill='#a0b3bc')
                divider += 21
            draw.line((18, divider, 342, divider), fill='#31434b')
            self.map_top = divider + 11
            draw.text((18, self.map_top), 'Tile overview', font=self.heading, fill='#a8e1c5')
            draw.text((18, self.map_top+47), 'Up = +Y', font=self.label, fill='#a0b3bc')
            draw.rectangle((18, self.map_top+77, 28, self.map_top+87), fill='#626d76')
            draw.text((37, self.map_top+73), 'Full tile', font=self.label, fill='#d8e4e9')
            draw.rectangle((18, self.map_top+102, 28, self.map_top+112), fill='#4ade80')
            draw.text((37, self.map_top+98), 'In view', font=self.label, fill='#d8e4e9')
            draw.polygon([(23, self.map_top+123), (28, self.map_top+128),
                          (23, self.map_top+133), (18, self.map_top+128)], fill='#ffc85c')
            draw.text((37, self.map_top+119), 'Vantage point', font=self.label, fill='#d8e4e9')
            divider += self.MAP_HEIGHT
            draw.line((18, divider, 342, divider), fill='#31434b')
            draw.text((18, divider+12), 'Coordinates', font=self.heading, fill='#a8e1c5')
            for row, (label, value) in enumerate(coordinates):
                y = divider + 44 + row * 19
                draw.text((18, y), label, font=self.label, fill='#a0b3bc')
                draw.text((132, y), value, font=self.label, fill='#d8e4e9')
            divider += self.COORD_HEIGHT
            draw.line((18, divider, 342, divider), fill='#31434b')
            draw.text((18, divider+12), 'Navigation', font=self.heading, fill='#a8e1c5')
            controls = [
                ('W / S or scroll', 'Forward / back'),
                ('R / F', 'Horizontal forward / back'),
                ('A / D', 'Left / right'),
                ('Arrow keys', 'Look around'),
                ('Left drag', 'Look around'),
                ('Right drag', 'Pan'),
                ('Home / T', 'Fit / top view'),
                ('C / G', 'Color / ground only'),
                ('P', 'Point size'),
                ('Esc', 'Close'),
            ]
            for row, (key, action) in enumerate(controls):
                y = divider + 43 + row * 20
                draw.text((18, y), key, font=self.label, fill='#a8e1c5')
                draw.text((125, y), action, font=self.label, fill='#d8e4e9')
            renderer.TexParameteri(texture_target, 0x2801, 0x2600)  # min filter: nearest
            renderer.TexParameteri(texture_target, 0x2800, 0x2600)  # mag filter: nearest
            renderer.TexImage2D(texture_target, 0, 0x1908, self.WIDTH, height, 0,
                                0x1908, 0x1401, image.tobytes())
            renderer.check_error('controls texture upload')
            self.rendered_state = state

        renderer.Viewport(x, 0, self.WIDTH, height)
        renderer.UseProgram(0)
        renderer.Disable(0x0b71)  # GL_DEPTH_TEST
        renderer.textured_quad(top_down=True)
        self.draw_map(renderer, x, height, matrix, extents, vantage_xy)
        renderer.Enable(0x0b71)
        renderer.UseProgram(renderer.program)

    def draw_map(self, renderer, x, height, matrix, extents, vantage_xy):
        size = self.MAP_SIZE
        renderer.Viewport(x + self.WIDTH - size - 22,
                          height - self.map_top - size - 8, size, size)
        center, scale = overview_frame(extents, vantage_xy, size)
        half_x, half_y = extents[:2] / 2
        def vertex(px, py):
            renderer.Vertex2f((px - center[0]) * scale, (py - center[1]) * scale)
        renderer.Color3f(98/255, 109/255, 118/255)
        renderer.Begin(0x0005)  # GL_TRIANGLE_STRIP
        for px, py in [(-half_x, -half_y), (half_x, -half_y), (-half_x, half_y), (half_x, half_y)]:
            vertex(px, py)
        renderer.End()
        footprint = view_footprint(matrix, extents)
        if footprint:
            renderer.Color3f(74/255, 222/255, 128/255)
            renderer.Begin(0x0006)  # GL_TRIANGLE_FAN
            for px, py in footprint:
                vertex(px, py)
            renderer.End()
            renderer.Color3f(.69, 1., .74)
            renderer.Begin(0x0002)  # GL_LINE_LOOP
            for px, py in footprint:
                vertex(px, py)
            renderer.End()
        marker_x, marker_y = (vantage_xy - center) * scale
        for radius, color in [(5, (.07, .1, .13)), (3.5, (1., 200/255, 92/255))]:
            r = 2 * radius / size
            renderer.Color3f(*color)
            renderer.Begin(0x0006)  # GL_TRIANGLE_FAN
            for dx, dy in [(0, r), (r, 0), (0, -r), (-r, 0)]:
                renderer.Vertex2f(marker_x + dx, marker_y + dy)
            renderer.End()
        renderer.Color3f(1., 1., 1.)  # Keep the sidebar texture untinted.



class Camera:
    def __init__(self, info, aspect):
        bounds = info['bounds']
        self.extents = np.subtract(bounds[3:], bounds[:3])
        self.radius = max(float(np.linalg.norm(self.extents)) / 2, .001)
        self.near = max(self.radius * .00005, .00001)
        self.fit(aspect)

    def fit(self, aspect, top=False):
        self.yaw, self.pitch = (-math.pi/2, math.pi/2) if top else (-math.pi/4, .85)
        right, up, backward = self.axes()
        # tan(90° / 2) is 1, so a point's horizontal allowance equals its depth.
        half = self.extents / 2
        distance = max(np.abs(backward + axis) @ half
                       for axis in (right, -right, up * aspect, -up * aspect))
        self.position = backward * (distance * 1.15 + self.near)

    def vantage(self):
        return self.position

    def axes(self):
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        if abs(self.pitch) == math.pi / 2:
            cp = 0.
        return np.array([[-sy, cy, 0], [-sp*cy, -sp*sy, cp], [cp*cy, cp*sy, sp]])

    def rotate(self, yaw, pitch):
        self.yaw = math.remainder(self.yaw + yaw, math.tau)
        self.pitch = max(-math.pi/2, min(math.pi/2, self.pitch + pitch))

    def navigate(self, forward, strafe, yaw, pitch, elapsed, *, horizontal=0):
        if not (forward or strafe or yaw or pitch or horizontal):
            return False
        self.rotate(yaw * elapsed * 1.2, pitch * elapsed * 1.0)
        if forward or strafe or horizontal:
            right, _, backward = self.axes()
            # Yaw retains the screen's horizontal forward direction at nadir.
            ground_forward = np.array([-math.cos(self.yaw), -math.sin(self.yaw), 0])
            motion = -forward * backward + strafe * right + horizontal * ground_forward
            # Slow down near the tile so close inspection allows small movements.
            outside = np.maximum(np.abs(self.position) - self.extents / 2, 0)
            speed = max(self.radius * .025, float(np.linalg.norm(outside)) * .85)
            self.position += motion * (speed * elapsed / max(1, float(np.linalg.norm(motion))))
        return True

    def pan(self, dx, dy, width):
        right, up, backward = self.axes()
        distance = max(backward @ self.position, self.radius * .025)
        self.position += (-dx * right + dy * up) * (2 * distance / width)

    def matrix(self, aspect):
        right, up, backward = self.axes()
        forward = -backward
        far = max(float(np.linalg.norm(self.position)) + self.radius + self.near, 2 * self.near)
        # clip.w is forward distance. Map near and far depths to -w and +w.
        depth_scale = (far + self.near) / (far - self.near)
        basis = np.array([right, up * aspect, forward * depth_scale, forward])
        offset = -basis @ self.position
        offset[2] -= 2 * far * self.near / (far - self.near)
        # CPU helpers use row vectors. Store the transposed matrix contiguously
        # so OpenGL reads those same coefficients in column-major order.
        return np.column_stack((basis, offset)).T.astype(np.float32, order='C')


def dimensions(sdl, window):
    width, height = C.c_int(), C.c_int()
    sdl.SDL_GL_GetDrawableSize(window, C.byref(width), C.byref(height))
    return max(width.value, 1), max(height.value, 1)


def report_preparation(path, cache_dir, progress=lambda count, total: None):
    path = point_cloud_path(path)
    start = perf_counter()
    packed, info, cached = prepare(path, cache_dir, progress)
    print(f'{"Cache lookup" if cached else "LAZ decode and cache write"}: '
          f'{perf_counter()-start:.3f} s | {info["count"]:,} points | '
          f'{info["count"] * VERTEX.itemsize / 1e6:.1f} MB', flush=True)
    start = perf_counter()
    vertices, blocks, indexed = prepare_spatial(packed, info, progress)
    print(f'{"Spatial cache lookup" if indexed else "Spatial cache build"}: '
          f'{perf_counter()-start:.3f} s', flush=True)
    return vertices, info, blocks


def coordinate_rows(camera, georef, point, center, eye):
    azimuth = 'Vertical view'
    if abs(math.cos(camera.pitch)) > 1e-10:
        forward = np.array([-math.cos(camera.yaw), -math.sin(camera.yaw), 0.])
        step = max(float(max(camera.extents[:2])) * .01, 1e-7)
        azimuth = georef.azimuth(eye, forward, step)
    inclination = round(-math.degrees(camera.pitch), 1)
    inclination_text = f'{inclination:+.1f}°' if inclination else '0.0°'
    point_label = 'Center point' if center else 'Cursor point'
    point_value = 'No point in view'
    if point is not None:
        point_value = georef.location(point)
    return ((point_label, point_value),
            ('Point elev.', georef.elevation(point) if point is not None else '—'),
            ('Vantage', georef.location(eye)),
            ('View azimuth', azimuth),
            ('View inclination', inclination_text),
            ('Vantage elev.', georef.elevation(eye)))


def benchmark_tile(sdl, window, renderer, packed, info, blocks, frames):
    width, height = dimensions(sdl, window)
    start = perf_counter()
    renderer.upload(packed, info, blocks, count_classes=False)
    print(f'Memory-mapped read + GPU upload: {perf_counter()-start:.3f} s', flush=True)
    camera = Camera(info, width/height)
    start = perf_counter()
    first_count = renderer.draw(width, height, camera.matrix(width/height))
    renderer.Finish()
    renderer.check_error('first frame')
    print(f'First draw: {(perf_counter()-start)*1000:.1f} ms', flush=True)
    pixels = np.empty((height, width, 4), dtype=np.uint8)
    renderer.ReadPixels(0, 0, width, height, 0x1908, 0x1401, pixels.ctypes.data)
    renderer.check_error('frame readback')
    colored = np.count_nonzero(pixels[:, :, 0] > 40)
    if not colored:
        raise RuntimeError('Full-resolution draw produced no visible terrain')
    print(f'{first_count:,} / {renderer.count:,} vertices submitted in the fitted view | '
          f'{colored:,} terrain pixels')
    for label, approach in [('Fitted', 1), ('Close-up', 8)]:
        camera.fit(width/height)
        distance = np.linalg.norm(camera.position) / approach
        # Keep the benchmark orbit above the tile even for a tall scan.
        distance = max(distance, (camera.extents[2] / 2 + camera.near) / math.sin(camera.pitch))
        times, counts = [], []
        for _ in range(frames):
            start = perf_counter()
            camera.yaw += .012
            camera.position = camera.axes()[2] * distance
            counts.append(renderer.draw(width, height, camera.matrix(width/height)))
            renderer.Finish()
            times.append(perf_counter()-start)
        renderer.check_error('orbit benchmark')
        print(f'{label} | {len(times)} orbit frames at {width} × {height} | '
              f'{np.median(counts):,.0f} median vertices submitted | '
              f'{len(times)/sum(times):.1f} FPS, median {np.median(times)*1000:.1f} ms, '
              f'p95 {np.percentile(times,95)*1000:.1f} ms (no swap)', flush=True)
    print(f'Peak process RSS: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.1f} MiB')
    return


def run_interactive(sdl, window, renderer, args):
    menu = FileMenu(renderer)
    sidebar = ControlsSidebar(renderer)
    terrain_frame = TerrainFrame(renderer)
    camera = georef = picker = matrix = None
    mode, point_size = 1, 1
    applied_hidden = frozenset()
    displayed_point = displayed_source = None
    pick_future = requested_pick = None
    next_pick = 0.
    load_future = None
    load_path = args.tile
    directory = load_path.parent if load_path.parent.is_dir() else ROOT
    progress = (0, 1)
    cancelled = Event()
    dirty = menu_dirty = True
    previous_frame = perf_counter()
    event = C.create_string_buffer(56)  # SDL_Event ABI

    def report_progress(count, total):
        nonlocal progress
        if cancelled.is_set():
            raise InterruptedError('Loading cancelled')
        progress = count, total

    loader = ThreadPoolExecutor(max_workers=1)
    pick_worker = ThreadPoolExecutor(max_workers=1)
    try:
        if load_path.is_file():
            load_future = loader.submit(report_preparation, load_path, args.cache_dir, report_progress)
        else:
            menu.status = f'{load_path.name} not found. Use File → Open.'
        keyboard = sdl.SDL_GetKeyboardState(None)
        # SDL scancodes for A, D, F, R, S, W and Right, Left, Down, Up.
        a, d, f, r, back, w = 4, 7, 9, 21, 22, 26
        home_key = (1 << 30) | 74  # SDL SDLK_HOME
        right_key, left_key, down, up_key = 79, 80, 81, 82
        while True:
            width, window_height = dimensions(sdl, window)
            height = max(1, window_height - menu.HEIGHT)
            terrain_width = max(width - sidebar.WIDTH, 1)
            open_requested = False
            while sdl.SDL_PollEvent(event):
                kind, = struct.unpack_from('=I', event)
                if kind == 0x100:
                    return
                if kind == 0x200:  # SDL_WINDOWEVENT
                    dirty = True
                    width, window_height = dimensions(sdl, window)
                    height = max(1, window_height - menu.HEIGHT)
                    terrain_width = max(width - sidebar.WIDTH, 1)
                elif kind == 0x300 and not event[13][0]:  # Ignore auto-repeat for toggles.
                    key, = struct.unpack_from('=i', event, 20)
                    modifiers, = struct.unpack_from('=H', event, 24)
                    if key == ord('o') and modifiers & 0x00c0:  # SDL KMOD_CTRL
                        open_requested = True
                        continue
                    if key == 27:
                        if menu.open:
                            menu.open = False
                            menu_dirty = True
                            continue
                        return
                    if menu.open:
                        if key == 13:
                            open_requested = True
                        continue
                    if camera is None or load_future is not None:
                        continue
                    if key in (home_key, ord('t')):
                        camera.fit(terrain_width/height, key == ord('t'))
                        dirty = True
                    elif key == ord('c'):
                        mode = (mode + 1) % 3
                        dirty = True
                    elif key == ord('g'):
                        sidebar.toggle_ground_only()
                        dirty = True
                    elif key == ord('p'):
                        point_size = point_size % 3 + 1
                        dirty = True
                elif kind == 0x401 and event[16][0] == 1:  # Left mouse down
                    x, y = struct.unpack_from('=ii', event, 20)
                    if y < menu.HEIGHT or menu.open:
                        open_requested |= menu.click(x, y)
                        menu_dirty = True
                    elif camera is not None and load_future is None and x >= terrain_width:
                        dirty |= sidebar.toggle_row(x - terrain_width, y - menu.HEIGHT, height)
                elif kind == 0x400 and camera is not None and load_future is None and not menu.open:
                    buttons, x, y, dx, dy = struct.unpack_from('=Iiiii', event, 16)
                    if x < terrain_width and y >= menu.HEIGHT and buttons & 1:
                        camera.rotate(-dx * .006, dy * .006)
                        dirty = True
                    elif x < terrain_width and y >= menu.HEIGHT and buttons & 6:
                        camera.pan(dx, dy, terrain_width)
                        dirty = True
                elif kind == 0x403 and camera is not None and load_future is None and not menu.open:
                    delta, direction = struct.unpack_from('=iI', event, 20)
                    delta = max(-50, min(50, -delta if direction else delta))
                    mouse_x, mouse_y = C.c_int(), C.c_int()
                    sdl.SDL_GetMouseState(C.byref(mouse_x), C.byref(mouse_y))
                    if mouse_y.value < menu.HEIGHT:
                        continue
                    if mouse_x.value >= terrain_width:
                        dirty |= sidebar.scroll_legend(delta, height)
                    elif delta:
                        forward = 1 if delta > 0 else -1
                        # Each notch moves like a brief press of W or S.
                        for _ in range(abs(delta)):
                            camera.navigate(forward, 0, 0, 0, .12)
                        dirty = True

            if open_requested:
                menu.open = False
                menu_dirty = True
                if load_future is None:
                    try:
                        selected = choose_point_cloud(directory)
                        if selected is not None:
                            load_path = selected
                            directory = selected.parent
                            progress = (0, 1)
                            load_future = loader.submit(report_preparation, selected, args.cache_dir, report_progress)
                    except (ValueError, OSError, RuntimeError) as exc:
                        menu.status = str(exc)
                    previous_frame = perf_counter()

            if load_future is not None:
                count, total = progress
                status = f'Loading {load_path.name} · {count:,} / {total:,}' if count else f'Loading {load_path.name}…'
                if load_future.done():
                    try:
                        packed, info, blocks = load_future.result()
                        renderer.upload(packed, info, blocks, count_classes=True)
                    except (OSError, ValueError, RuntimeError, struct.error) as exc:
                        status = f'Could not open {load_path.name}: {exc}'
                        print(status, file=sys.stderr, flush=True)
                    else:
                        if georef is not None:
                            georef.close()
                        georef = TileCoordinates(load_path, info)
                        picker = PointPicker(packed, info, blocks, np.flatnonzero(renderer.class_counts))
                        if pick_future is not None:
                            pick_future.cancel()
                        pick_future = requested_pick = None
                        displayed_point = displayed_source = None
                        sidebar.set_tile(renderer)
                        camera = Camera(info, terrain_width/height)
                        sdl.SDL_SetWindowTitle(window, f'{info["name"]} | {renderer.count:,} points'.encode())
                        status = ''
                        dirty = True
                    load_future = None
                    previous_frame = perf_counter()
                menu_dirty |= status != menu.status
                menu.status = status

            if camera is None:
                if dirty or menu_dirty:
                    renderer.draw(width, window_height, None)
                    menu.draw(renderer, width, window_height)
                    sdl.SDL_GL_SwapWindow(window)
                    dirty = menu_dirty = False
                sleep(.008)
                continue

            now = perf_counter()
            elapsed = min(now - previous_frame, .35)
            previous_frame = now
            moved = load_future is None and not menu.open and camera.navigate(
                keyboard[w] - keyboard[back], keyboard[d] - keyboard[a],
                keyboard[left_key] - keyboard[right_key], keyboard[down] - keyboard[up_key],
                elapsed, horizontal=keyboard[r] - keyboard[f],
            )
            mouse_x, mouse_y = C.c_int(), C.c_int()
            sdl.SDL_GetMouseState(C.byref(mouse_x), C.byref(mouse_y))
            center = not (sdl.SDL_GetMouseFocus() == window
                          and 0 <= mouse_x.value < terrain_width
                          and menu.HEIGHT <= mouse_y.value < window_height
                          and not menu.open)
            pixel = (terrain_width/2, height/2) if center else (mouse_x.value+.5, mouse_y.value-menu.HEIGHT+.5)
            hidden = frozenset(sidebar.hidden)
            if dirty or moved:
                matrix = camera.matrix(terrain_width/height)

            point_source = (center, hidden)
            readout_dirty = displayed_source != point_source
            if readout_dirty:
                displayed_source = point_source
                displayed_point = None
            if pick_future is not None and pick_future.done():
                if requested_pick[3] == center and requested_pick[4] == hidden:
                    displayed_point = pick_future.result()
                    readout_dirty = True
                pick_future = None
            pick_key = (matrix.tobytes(), (terrain_width, height), pixel, center, hidden, point_size)
            if pick_future is None and pick_key != requested_pick and now >= next_pick:
                requested_pick = pick_key
                pick_future = pick_worker.submit(picker.pick, matrix, pick_key[1],
                                                 pixel, hidden, point_size, center)
                next_pick = now + .08

            if dirty or moved or readout_dirty or menu_dirty:
                if dirty or moved:
                    if applied_hidden != hidden:
                        applied_hidden = hidden
                        renderer.set_hidden_classes(hidden)
                    renderer.draw(terrain_width, height, matrix, mode, point_size)
                    terrain_frame.capture(renderer, terrain_width, height)
                else:
                    terrain_frame.restore(renderer)
                eye = camera.vantage()
                rows = coordinate_rows(camera, georef, displayed_point, center, eye)
                sidebar.draw(renderer, terrain_width, height, mode, matrix,
                             camera.extents, rows, eye[:2])
                menu.draw(renderer, width, window_height)
                sdl.SDL_GL_SwapWindow(window)
                dirty = menu_dirty = False
            else:
                sleep(.008)

    finally:
        cancelled.set()
        loader.shutdown(cancel_futures=True)
        pick_worker.shutdown(cancel_futures=True)
        if georef is not None:
            georef.close()


def run(args):
    sdl, window, context = init_sdl(args.offscreen)
    try:
        renderer = Renderer(sdl.SDL_GL_GetProcAddress)
        print('OpenGL renderer:', renderer.GetString(0x1f01).decode(), flush=True)
        if args.benchmark:
            packed, info, blocks = report_preparation(args.tile, args.cache_dir)
            benchmark_tile(sdl, window, renderer, packed, info, blocks, args.benchmark)
        else:
            run_interactive(sdl, window, renderer, args)
    finally:
        sdl.SDL_GL_DeleteContext(context)
        sdl.SDL_DestroyWindow(window)
        sdl.SDL_Quit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tile', nargs='?', type=Path, default=DEFAULT_TILE)
    parser.add_argument('--cache-dir', type=Path, default=ROOT / '.cache/full-resolution')
    parser.add_argument('--prepare-only', action='store_true', help='Decode or verify cache without opening a window')
    parser.add_argument('--benchmark', type=int, metavar='FRAMES', help='Measure this many orbit draws and exit')
    parser.add_argument('--offscreen', action='store_true', help='Use an offscreen SDL context for a benchmark')
    args = parser.parse_args()
    if (args.benchmark is not None and args.benchmark < 1) or (args.offscreen and not args.benchmark):
        parser.error('Benchmark frame count must be positive, and --offscreen requires --benchmark')
    try:
        if args.prepare_only:
            report_preparation(args.tile, args.cache_dir)
            print(f'Peak process RSS: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.1f} MiB')
        else:
            if args.offscreen:
                os.environ.setdefault('SDL_VIDEODRIVER', 'offscreen')
            run(args)
    except (ValueError, OSError, RuntimeError) as error:
        print(f'Terrain: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
