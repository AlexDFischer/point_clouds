import math
import unittest

import numpy as np

from native_viewer import Camera


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.camera = Camera({'bounds': [-500, -500, -50, 500, 500, 50]}, 1.2)
        self.camera.fit(1.2, top=True)

    def test_arrows_rotate_without_translating_vantage(self):
        eye = self.camera.vantage().copy()
        previous = self.camera.matrix(1.2)
        self.camera.navigate(0, 0, 1, -1, .25)
        np.testing.assert_array_equal(self.camera.vantage(), eye)
        self.assertLess(self.camera.pitch, math.pi/2)
        self.assertGreater(self.camera.yaw, -math.pi/2)
        matrix = self.camera.matrix(1.2)
        self.assertFalse(np.array_equal(previous, matrix))
        on_axis = eye - self.camera.axes()[2] * 10
        clip = np.r_[on_axis, 1] @ matrix
        np.testing.assert_allclose(clip[[0, 1, 3]], [0, 0, 10], atol=1e-4)

    def test_forward_down_and_horizontal_strafe(self):
        eye = self.camera.vantage().copy()
        self.camera.navigate(1, 0, 0, 0, .25)
        np.testing.assert_array_equal(self.camera.vantage()[:2], eye[:2])
        self.assertLess(self.camera.vantage()[2], eye[2])
        closer = self.camera.vantage()[2]
        self.camera.navigate(-1, 0, 0, 0, .25)
        np.testing.assert_array_equal(self.camera.vantage()[:2], eye[:2])
        self.assertGreater(self.camera.vantage()[2], closer)

        for pitch in (0, math.pi/4, math.pi/2):
            self.camera.pitch = pitch
            before = self.camera.vantage().copy()
            self.camera.navigate(0, 1, 0, 0, .25)
            self.assertEqual(self.camera.vantage()[2], before[2])
            self.assertGreater(np.linalg.norm(self.camera.vantage()[:2] - before[:2]), 0)

        self.camera.pitch = 0.
        before = self.camera.vantage().copy()
        self.camera.navigate(1, 0, 0, 0, .25)
        self.assertEqual(self.camera.vantage()[2], before[2])
        self.assertGreater(np.linalg.norm(self.camera.vantage()[:2] - before[:2]), 0)

    def test_fixed_field_of_view_and_forward_motion_increases_apparent_size(self):
        self.camera.position[:] = [0, 0, 250]

        def apparent_x(x, z=0):
            clip = np.array([x, 0, z, 1]) @ self.camera.matrix(1.2)
            return clip[0] / clip[3]

        self.assertAlmostEqual(apparent_x(250), 1, places=6)
        before = apparent_x(10)
        self.camera.navigate(1, 0, 0, 0, .5)
        self.assertGreater(apparent_x(10), before)
        # At any distance, the 45-degree ray reaches the same horizontal edge.
        self.assertAlmostEqual(apparent_x(self.camera.position[2]), 1, places=6)

    def test_opengl_matrix_buffer_matches_cpu_projection_at_high_altitude(self):
        import ctypes

        self.camera.position[:] = [80, -75, 11400]
        matrix = self.camera.matrix(1.56)
        # glUniformMatrix4fv reads the memory behind the pointer without strides.
        upload = np.ctypeslib.as_array((ctypes.c_float * 16).from_address(matrix.ctypes.data))
        upload = upload.reshape(4, 4)
        corners = np.array([[-500, -500, 50, 1], [500, 500, -50, 1]])
        gpu_clip = corners @ upload
        np.testing.assert_allclose(gpu_clip, corners @ matrix)
        screen = gpu_clip[:, :2] / gpu_clip[:, 3:4]
        self.assertLess(np.abs(screen).max(), .1)

    def test_ground_forward_preserves_elevation_and_tracks_nadir_screen_up(self):
        self.camera.yaw = .61
        for pitch in (0., .85, math.pi/2):
            self.camera.pitch = pitch
            before = self.camera.position.copy()
            self.camera.navigate(0, 0, 0, 0, .12, horizontal=1)
            delta = self.camera.position - before
            self.assertEqual(delta[2], 0)
            _, up, backward = self.camera.axes()
            expected = up if pitch == math.pi/2 else -backward
            expected[2] = 0.
            np.testing.assert_allclose(delta / np.linalg.norm(delta),
                                       expected / np.linalg.norm(expected))
            before_back = self.camera.position.copy()
            self.camera.navigate(0, 0, 0, 0, .12, horizontal=-1)
            step_back = self.camera.position - before_back
            self.assertEqual(step_back[2], 0)
            self.assertLess(step_back @ delta, 0)
