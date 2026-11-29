# Terrain — native point-cloud viewer

Terrain is a local Linux viewer for full-resolution LAS and LAZ point clouds.

## Run

Install [Pixi](https://pixi.prefix.dev/latest/installation/) and run these
commands from the repository root.

```sh
pixi install --locked --manifest-path viewer/pixi.toml
./viewer/run-native.sh
```

Terrain opens the file specified by `default_point_cloud` in
[settings.yaml](settings.yaml). That path can be absolute or relative to
the settings file.
Use **File → Open** or **Ctrl+O** to select one or more LAS or LAZ files.
Each selection replaces the current set. Tiles opened together must share
their horizontal and vertical coordinate reference systems. The first tile
sets the initial view and the reference tile width. You can also pass a
single file path as the first command-line argument. The window, menu, file
picker, and sidebar use Qt Widgets. Its viewport uses desktop OpenGL through
`QOpenGLWidget`.

### How the environment is built

1. **Pixi** reads [pixi.toml](pixi.toml), solves the dependencies for
   `linux-64`, writes `pixi.lock`, and installs into `viewer/.pixi/`.
   Track the manifest and generated lockfile in Git. The `--locked` flag
   checks the lockfile against the manifest and installs the recorded builds.
2. **Conda-forge** provides the package builds. The environment includes
   Python 3.13, NumPy, PyYAML, SciPy, PyQt6 with the Qt Wayland plugin,
   the PDAL Python bindings and native library, PROJ, and SDL2 for the
   offscreen benchmark. Pixi installs these Conda packages directly.
3. **The launcher** uses Pixi's `terrain` task when Pixi is available.
   The UI, LAZ worker, and triangulation worker use the same environment.
   The host supplies the graphics driver and desktop session.

For a manual split setup, you can use a dedicated Conda PDAL environment
with system Qt. Set `POINT_CLOUD_PDAL_PYTHON` and
`POINT_CLOUD_QT_PYTHON` to the two interpreters, or set
`POINT_CLOUD_PYTHON` to one interpreter that has every dependency.
Without Pixi, the launcher also checks `viewer/.cache/pdal-env/` for the
PDAL worker.


- Hold **W / S** or scroll up/down over the terrain to move along the line
  of sight, including up or down when tilted. All keyboard translation,
  wheel motion, and panning scale with distance to the center point.
  Hold **R / F** to move forward
  or backward horizontally at a constant elevation. In top view, R moves
  toward the top of the screen and F toward the bottom. **A / D** strafe
  horizontally. **T / G** move vertically up and down at the same X/Y location.
- The **arrow keys** rotate the view in place by default. Toggle **Orbit with
  arrow keys** in Navigation or press **Ctrl+R** to rotate around the point
  used for the center readout. Left-drag rotates in place.
- Right-drag pans by moving the camera. The view has a fixed 90° horizontal
  field of view. Move closer with **W** or farther away with **S** to change
  the apparent size of the terrain.
- Left-click a point to highlight it and inspect its source record in the
  **Selected point** panel.
- Drag the divider beside the right sidebar to change its width. A guide
  follows the cursor and the viewport resizes when you release it.
- Click the arrow beside a sidebar heading to collapse or expand that section.
- **Home** fits the 3D view, **Shift+T** fits the top view, **C** cycles coloring,
  **Shift+G** toggles ground only, and **P** cycles the 1, 2, and 3 pixel point
  diameter presets.
- **Esc** closes the viewer.

Edit [settings.yaml](settings.yaml) to customize any keyboard binding.
Use a quoted key or a single shortcut chord such as `"J"` or `"Ctrl+O"`.
Restart the viewer to load the changes. The Navigation pane displays the
active bindings.

Points render as 3-pixel circles by default. Change **Point diameter** under
**Classifications** while viewing a tile, or set `point_size_px` in
[settings.yaml](settings.yaml) to choose a different startup diameter.

Reorder the entries under `sidebar_sections` in [settings.yaml](settings.yaml)
to change the sidebar order. Set `expanded: false` on any entry to start it
collapsed. Restart the viewer to apply these defaults.

The file's `class_colors` mapping also lets you change the sidebar swatch
and the color used in Classification mode. Values are quoted hex colors
such as `2: "#d7b97b"` for ground. Any LAS class code from 0 to 255 can
be added, and codes omitted from the mapping keep their fallback colors.

The viewer opens in classification color mode. The **Classifications** legend
shows the LAS class code, color, exact point count, and percentage
for each class present. Click a checkbox or its row to show or hide that class
in any color mode. **Shift+G** toggles ground only and restores the previous selection.
Counts include every point in the tiles currently loaded for rendering,
including hidden points. Scroll over the sidebar to see more classes when the
list exceeds the available space. Standard class names follow the
[ASPRS LAS 1.4 specification](https://www.asprs.org/wp-content/uploads/2019/03/LAS_1_4_r14.pdf).

**Tile overview** shows all opened tile bounds in gray and the camera footprint in
green, with the positive Y axis up. For a multi-tile scene, only tiles overlapping
a one-tile-wide square centered on the vantage point enter the main viewport,
up to four at a time. The renderer clips terrain beyond one tile width of
horizontal distance from the vantage point. Nearby tiles are loaded at full
resolution as you move, and distant tiles release their GPU buffers.
Right-click a tile to copy its filename, full path, or center in WGS 84, fit
the camera to its top view, build a triangulation, or close it. Closing a
tile removes it from the scene and releases its GPU buffers. The footprint projects the camera
view through the tile's elevation range. It describes the area in view before
accounting for terrain occlusion or classification filters. The gold
diamond marks the vantage point projected onto the XY plane. The map
expands to keep the vantage point in view. The FPS readout below
the map measures presented terrain frames and shows **Idle** after redrawing
stops.


**Coordinates** shows the point under the cursor using the frontmost point
when rendered points overlap. Over a gap, it finds the nearest on-screen
point by pixel distance. When the cursor is in the sidebar or outside the
window, it shows the center point. Within `navigation_center_radius_px`
of screen center (10 pixels by default), this is the return closest to the
vantage. If the circle is empty, the center point is the visible return
closest to the screen center by pixel distance.
Picking respects the classification checkboxes. The section also shows
the virtual vantage location and elevation, view azimuth clockwise from
true north, and view inclination from the horizon. Positive inclination
looks up and negative inclination looks down. Azimuth is undefined when
looking straight up or down. The vantage is the perspective camera's eye position.

Horizontal positions use WGS84 latitude and longitude, converted from the
tile's horizontal CRS using the PROJ library and its database. Elevations
use the tile's source vertical datum and units. Tiles without a usable
horizontal CRS show a location message and an azimuth relative to grid north.

Press **Ctrl+K** to focus **Jump to point**, then enter WGS 84 latitude and
longitude and press Enter. The camera centers on the closest return by
horizontal distance within the loaded tile's bounds. It keeps its viewing
angles and distance to the previous center point. If the current view has
no visible points, it uses the distance to the tile center instead.

**Selected point** shows the classification, coordinates, and per-point
fields available from the LAS/LAZ reader, including named extra dimensions.
Press **Ctrl+C** or click the button beside the WGS 84 coordinate to copy
decimal latitude and longitude, separated by a comma. A brief notification
shows what was copied.
The row after `GpsTime` shows the UTC date and time in `yyyy-mm-dd hh:mm:ss`.
Files that store only seconds within a GPS week lack the week number needed
to determine a calendar date.
Clicking picks the nearest point by screen distance within
`selection_radius_px` in [settings.yaml](settings.yaml), which defaults to
10 pixels. Hidden classifications are excluded. The selection stays in place
as you navigate. Clicking beyond the selection radius clears it.

## Full-resolution rendering and benchmarks

The first open decodes every point in a worker process and writes a compact
16-byte record for each source point in file order. Coordinates are relative
to the tile center, and class and intensity are preserved. The original
LAS/LAZ remains the source for precise survey coordinates. Subsequent opens
memory-map a spatially ordered copy of the cache and upload all points to one
OpenGL buffer. A disk index tracks original record numbers for point
inspection, using four bytes per point for typical tiles. During navigation
the renderer skips blocks lying entirely
outside the camera frustum. It submits every point from blocks that intersect
the view, with full point density at every viewing distance.

Use **Build triangulation** in the sidebar to cache a shaded XY Delaunay mesh
for the first tile, or right-click any tile in **Tile overview** and select
**Build triangulation**. A tile can be built while it is outside the current
view. The sidebar shows progress for one build at a time.
Use **Number of cores** to set the worker count before starting a build.
Terrain starts at four workers, or the number of available logical CPUs
when fewer are available. Worker count has no effect on cache reuse.
Press **Ctrl+F** to toggle faces globally at the same camera position. With
faces enabled, tiles with a ready mesh display faces and other tiles display
points. Cached meshes are loaded as their tiles enter the view.
Face generation uses geometry alone. Each shaded face uses the palette
color of the majority class of its three vertices. If all three differ,
the rarest of those classes across the entire tile wins, with the lower
class code breaking exact frequency ties. Class checkboxes filter the
point view. Click inspection still reads the source point cloud.

The `triangulation` section of [settings.yaml](settings.yaml) controls gaps.
`max_edge_length` sets an absolute edge cap in source units.
`edge_spacing_ratio` limits edges relative to the smaller
of the two endpoints' local XY spacing estimates.
`spacing_neighbors` sets how many neighboring returns contribute to each
median spacing estimate. Terrain keeps the lowest return when several
share exactly the same XY coordinates.

The first pass applies both edge limits in 3D. The second pass can add
faces across steep changes in elevation when all their horizontal edges
pass both limits. A steep face must grow from an edge shared by exactly
one existing face, and every edge can belong to at most two faces when
adding steep faces. Skinny triangles can pass when their edges are short
enough. Each block triangulates with its existing overlap, so a triangle
whose circumcircle extends beyond that overlap can disagree with adjacent
blocks near a seam.

Restart after editing thresholds and click **Build triangulation** again.
Terrain reuses cached meshes only when the tile and thresholds match.
The mesh represents a single surface in XY, so it can't represent separate
surfaces stacked vertically at the same location.

```bash
./viewer/run-native.sh point_clouds/USGS_LPC_MT_Statewide_Phase2_2020_B20_319451.laz --benchmark 30
./viewer/run-native.sh --prepare-only
```

Benchmark mode opens a window, checks the first frame for terrain pixels, then
times unsampled orbit draws at the fitted distance and a closer camera position. It reports
the submitted point count, OpenGL renderer, cache lookup,
memory-mapped read and upload, first draw, frame timings, and peak process RSS.
The upload includes reading the mapped file, which can be faster when the OS
has cached it. Frame timing includes GPU synchronization and excludes window
presentation. RSS measures process memory and is not a VRAM measurement.
The standard benchmark uses the Qt viewport. Use `--offscreen --benchmark 5`
for a renderer-only smoke test without a display. That mode uses SDL2 to
create an offscreen GL context. If OpenGL reports `llvmpipe`, the numbers
measure CPU rendering.

Full-resolution caches live in the repository's `.cache/full-resolution/`. The largest
1 km tile uses about 655 MB for the source-order cache and another 655 MB for
the spatially ordered copy. The viewer builds the spatial copy once, reusing
any existing source-order cache. Remove all files for an unused tile to reclaim
the space. The next open will rebuild them from the original file.


## Verification

Run `pixi run --locked --manifest-path viewer/pixi.toml test-viewer` from the
repository root. In a manual split setup, run
`python -m unittest discover -s viewer/tests` in the PDAL environment and
`python -m unittest viewer.tests.test_triangulation` in the Qt/SciPy environment.
