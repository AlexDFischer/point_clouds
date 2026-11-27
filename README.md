# Terrain — native point-cloud viewer

Terrain is a local Linux viewer for full-resolution LAS and LAZ point clouds.

## Run

`./run-native.sh` opens `point_clouds/USGS_LPC_NM_SouthEast_2018_D19_13S_ER_29500_49000.laz`.
Use **File → Open** or **Ctrl+O** to open another LAS or LAZ file in the same
window, or pass its path as the first command-line argument. The Linux viewer
uses Qt's file dialog when PySide6 or PyQt6 is installed, with KDialog or Zenity
available as desktop fallbacks.
The viewer requires the SDL2 runtime, desktop OpenGL, PROJ, and a Python
environment with NumPy, PDAL with LAZ support, and Pillow 10.1 or newer.
The launcher looks for the project's `.venv` and the
`from_scratch_sinkholes` conda environment. Set `POINT_CLOUD_PYTHON` to
choose another interpreter.

- Hold **W / S** or scroll up/down over the terrain to move along the line
  of sight, including up or down when tilted. Hold **R / F** to move forward
  or backward horizontally at a constant elevation. In top view, R moves
  toward the top of the screen and F toward the bottom. **A / D** strafe
  horizontally.
- The **arrow keys** rotate the view in place. Left and right change azimuth,
  and up and down change inclination. Left-drag also rotates in place.
- Right-drag pans by moving the camera. The view has a fixed 90° horizontal
  field of view. Move closer with **W** or farther away with **S** to change
  the apparent size of the terrain.
- **Home** fits the 3D view, **T** fits the top view, **C** cycles coloring,
  **G** toggles ground only, and **P** cycles point size.
- **Esc** closes the viewer.

The viewer opens in classification color mode. The **Classifications** legend
shows the LAS class code, color, exact full-tile point count, and percentage
for each class present. Click a checkbox or its row to show or hide that class
in any color mode. **G** toggles ground only and restores the previous selection.
Counts describe the entire tile, including hidden points. Scroll over the sidebar to see more classes when the
list exceeds the available space. Standard class names follow the
[ASPRS LAS 1.4 specification](https://www.asprs.org/wp-content/uploads/2019/03/LAS_1_4_r14.pdf).

**Tile overview** shows the tile bounds in gray and the camera footprint in
green, with the tile's positive Y axis up. The footprint projects the camera
view through the tile's elevation range. It describes the area in view before
accounting for terrain occlusion or classification filters. The gold
diamond marks the vantage point projected onto the XY plane. The map
expands when the vantage point lies outside the tile.


**Coordinates** shows the point under the cursor using the frontmost point
when rendered points overlap. Over a gap, it finds the nearest on-screen
point by pixel distance. When the cursor is in the sidebar or outside the
window, it shows the point nearest the center of the terrain view.
Picking respects the classification checkboxes. The section also shows
the virtual vantage location and elevation, view azimuth clockwise from
true north, and view inclination from the horizon. Positive inclination
looks up and negative inclination looks down. Azimuth is undefined when
looking straight up or down. The vantage is the perspective camera's eye position.

Horizontal positions use WGS84 latitude and longitude, converted from the
tile's horizontal CRS using the PROJ library and its database. Elevations
use the tile's source vertical datum and units. Tiles without a usable
horizontal CRS show a location message and an azimuth relative to grid north.

## Full-resolution rendering and benchmarks

The first open decodes every point on a worker thread and writes a compact
16-byte record for each source point in file order. Coordinates are relative
to the tile center, and class and intensity are preserved. The original
LAS/LAZ remains the source for precise survey coordinates. Subsequent opens
memory-map a spatially ordered copy of the cache and upload all points to one
OpenGL buffer. During navigation the renderer skips blocks lying entirely
outside the camera frustum. It submits every point from blocks that intersect
the view, with full point density at every viewing distance.

```bash
./run-native.sh point_clouds/USGS_LPC_MT_Statewide_Phase2_2020_B20_319451.laz --benchmark 30
./run-native.sh --prepare-only
```

Benchmark mode opens a window, checks the first frame for terrain pixels, then
times unsampled orbit draws at the fitted distance and a closer camera position. It reports
the submitted point count, OpenGL renderer, cache lookup,
memory-mapped read and upload, first draw, frame timings, and peak process RSS.
The upload includes reading the mapped file, which can be faster when the OS
has cached it. Frame timing includes GPU synchronization and excludes window
presentation. RSS measures process memory and is not a VRAM measurement.
Use `--offscreen --benchmark 5` for an offscreen smoke test. If OpenGL reports
`llvmpipe`, the numbers measure CPU rendering.

Full-resolution caches live in `.cache/full-resolution/`. The largest
1 km tile uses about 655 MB for the source-order cache and another 655 MB for
the spatially ordered copy. The viewer builds the spatial copy once, reusing
any existing source-order cache. Remove all files for an unused tile to reclaim
the space. The next open will rebuild them from the original file.


## Verification

Run `python -m unittest discover -s tests` in the viewer's Python environment.

`aws_lidar.py` contains the reusable USGS Requester Pays backend and its
local usage limits. The native viewer currently opens local files.
