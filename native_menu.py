"""The SDL window's File menu and desktop file chooser."""
import ctypes as C
from importlib.util import find_spec
from pathlib import Path
from shutil import which
import subprocess
import sys


LAS_PATTERNS = '*.las *.laz *.LAS *.LAZ'


def point_cloud_path(path):
    path = Path(path).expanduser()
    if path.suffix.lower() not in {'.las', '.laz'}:
        raise ValueError('Choose a LAS or LAZ file.')
    if not path.is_file():
        raise ValueError(f'File not found: {path.name}')
    return path.resolve()


def choose_point_cloud(directory):
    kdialog = which('kdialog')
    zenity = which('zenity')
    binding = next((name for name in ('PySide6', 'PyQt6') if find_spec(name)), None)
    if binding:
        command = [sys.executable, str(Path(__file__).resolve()), binding, str(directory)]
    elif kdialog:
        command = [kdialog, '--title', 'Open point cloud', '--getopenfilename',
                   str(directory), f'LiDAR point clouds ({LAS_PATTERNS})']
    elif zenity:
        command = [zenity, '--file-selection', '--title=Open point cloud',
                   f'--filename={directory}/', f'--file-filter=LiDAR point clouds | {LAS_PATTERNS}']
    else:
        raise RuntimeError('Install PySide6, PyQt6, kdialog, or zenity to use the system file dialog.')
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode == 1 and not result.stdout:
        return None
    if result.returncode != 0:
        raise RuntimeError('The system file dialog could not open.')
    chosen = result.stdout.rstrip('\n')
    return point_cloud_path(chosen) if chosen else None


class FileMenu:
    HEIGHT = 29
    FILE_WIDTH = 58
    ITEM_WIDTH = 186
    ITEM_HEIGHT = 34

    def __init__(self, renderer):
        from PIL import Image, ImageDraw, ImageFont

        self.image = Image
        self.draw_image = ImageDraw.Draw
        self.font = ImageFont.load_default(size=15)
        self.texture = C.c_uint()
        renderer.GenTextures(1, C.byref(self.texture))
        self.open = False
        self.status = ''
        self.rendered = None

    def click(self, x, y):
        """Return True when the user chooses Open."""
        if 0 <= y < self.HEIGHT and x < self.FILE_WIDTH:
            self.open = not self.open
            return False
        selected = self.open and x < self.ITEM_WIDTH and self.HEIGHT <= y < self.HEIGHT + self.ITEM_HEIGHT
        self.open = False
        return selected

    def draw(self, renderer, width, height):
        image_height = self.HEIGHT + (self.ITEM_HEIGHT if self.open else 0)
        state = (width, self.open, self.status)
        renderer.BindTexture(0x0de1, self.texture)
        if self.rendered != state:
            image = self.image.new('RGBA', (width, image_height))
            painter = self.draw_image(image)
            painter.rectangle((0, 0, width, self.HEIGHT-1), fill='#18242c')
            painter.line((0, self.HEIGHT-1, width, self.HEIGHT-1), fill='#3a4b53')
            if self.open:
                painter.rectangle((0, 0, self.FILE_WIDTH-1, self.HEIGHT-1), fill='#314650')
                painter.rectangle((0, self.HEIGHT, self.ITEM_WIDTH-1, image_height-1),
                                  fill='#202f38', outline='#3a4b53')
                painter.text((13, self.HEIGHT+8), 'Open…', font=self.font, fill='#e0edeb')
                painter.text((self.ITEM_WIDTH-12, self.HEIGHT+8), 'Ctrl+O', anchor='ra',
                             font=self.font, fill='#a0b3bc')
            painter.text((14, 5), 'File', font=self.font, fill='#e0edeb')
            if self.status:
                status = self.status
                while status and self.font.getlength(status) > width - 84:
                    status = status[:-1]
                painter.text((72, 5), status, font=self.font, fill='#a0b3bc')
            renderer.TexParameteri(0x0de1, 0x2801, 0x2600)
            renderer.TexParameteri(0x0de1, 0x2800, 0x2600)
            renderer.TexImage2D(0x0de1, 0, 0x1908, width, image_height, 0,
                                0x1908, 0x1401, image.tobytes())
            self.rendered = state
        renderer.Viewport(0, height-image_height, width, image_height)
        renderer.UseProgram(0)
        renderer.Disable(0x0b71)
        renderer.Enable(0x0be2)  # GL_BLEND
        renderer.BlendFunc(0x0302, 0x0303)  # Source alpha, one minus source alpha.
        renderer.textured_quad(top_down=True)
        renderer.Disable(0x0be2)
        renderer.Enable(0x0b71)
        renderer.UseProgram(renderer.program)


if __name__ == '__main__':
    # Qt runs in its own process and does not take over SDL's event loop.
    from importlib import import_module

    widgets = import_module(f'{sys.argv[1]}.QtWidgets')
    app = widgets.QApplication([sys.argv[0]])
    path, _ = widgets.QFileDialog.getOpenFileName(
        None, 'Open point cloud', sys.argv[2], f'LiDAR point clouds ({LAS_PATTERNS})')
    if path:
        print(path)
