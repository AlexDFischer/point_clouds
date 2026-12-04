# Working on cave entrance detection

## Goal and current stage

Use USGS aerial LiDAR to find terrain features that may be cave entrances.
The modeling direction is to evaluate open-weight point-cloud foundation
models, try a classifier on frozen features, and compare with fine-tuning
when the labeled data supports it. The longer-term output is a set of
candidates people can inspect. Terrain, the local viewer, is the first step
toward preparing and reviewing the training data. The repository currently
contains the viewer with free and Requester Pays USGS downloads. Annotation,
dataset export, model selection, training, and inference are future work.

- The owner reports about 200 known cave locations and about 200 reviewed
  candidates that turned out to be non-caves. Some rejected candidates
  resemble the target shape and may be useful examples of the geometry we
  want to retrieve. Keep confirmed cave status, target morphology, and
  uncertainty distinct when designing labels. Entrance coordinates are
  seed locations for reviewing the surrounding terrain.
- Preserve original LAS/LAZ returns. Survey classifications such as ground,
  vegetation, and snow are useful optional features and viewer filters.
  They can be wrong. Terrain meshing uses geometry and colors the result
  from the classes afterward.
- When designing evaluation, group nearby and overlapping examples by site,
  tile area, or survey before splitting. The practical questions are how
  many known entrances the system retrieves and how many candidates a
  person must review. Decide what a positive means before choosing
  training metrics.
- The viewer is intended to be shareable. Cross-platform support is
  desirable. Linux-only implementation choices are welcome when they
  materially improve speed, simplicity, or reliability. Linux is the
  supported environment today.
- Keep inspection responsive with full-resolution tiles. Spatial culling
  currently saves work while preserving all points that can contribute to
  the view. Test close-up interaction and tile transitions as well as the
  fitted view when changing navigation, cache layout, or rendering.

## Repository map

| Path | Responsibility |
| --- | --- |
| [README.md](README.md) | Project status, getting started, local file locations, and AWS helper usage. |
| [viewer/README.md](viewer/README.md) | Terrain setup, controls, configuration, cache management, and benchmarking. |
| [viewer/run-native.sh](viewer/run-native.sh), [viewer/pixi.toml](viewer/pixi.toml), [viewer/pixi.lock](viewer/pixi.lock) | Native entry point and reproducible Linux environment. The launcher sets the working directory to the repository root. |
| [viewer/native_viewer.py](viewer/native_viewer.py) | CLI, perspective Camera, OpenGL Renderer and shaders, point and face buffers, benchmark, and SDL2 offscreen setup. |
| [viewer/qt_viewer.py](viewer/qt_viewer.py) | Qt window, viewport, controls, tile catalog, neighbor loading, context menus, sidebar, and worker orchestration. Contains PyQt6 and PySide6 import paths. |
| [viewer/viewer_config.py](viewer/viewer_config.py), [viewer/settings.yaml](viewer/settings.yaml) | User settings and validation. Qt shortcut validation and display labels live in ViewerSettings in the Qt module. |
| [viewer/las_header.py](viewer/las_header.py), [viewer/tile_worker.py](viewer/tile_worker.py) | LAS header and path handling. The PDAL worker catalogs headers and CRS, prepares tiles, and reads individual source records. |
| [viewer/full_resolution.py](viewer/full_resolution.py), [viewer/spatial_tiles.py](viewer/spatial_tiles.py) | PDAL streaming, versioned packed vertices, 32 × 32 spatial ordering, block bounds, culling, and source-row indices. |
| [viewer/tile_scene.py](viewer/tile_scene.py), [viewer/minimap.py](viewer/minimap.py) | Tile neighborhood, per-tile matrix translation, cross-tile picking, and frustum geometry for the overview. |
| [viewer/local_tiles.py](viewer/local_tiles.py) | SQLite index of local LAS/LAZ bounds, CRS, and file versions for lookup before remote discovery. |
| [viewer/coordinates.py](viewer/coordinates.py), [viewer/gps_time.py](viewer/gps_time.py), [viewer/lidar_classes.py](viewer/lidar_classes.py) | PROJ transformations, point picking, LAS GPS time conversion, class labels, and palettes. |
| [viewer/triangulation.py](viewer/triangulation.py) | CPU mesh worker using SciPy Delaunay and nearest-neighbor spacing. Builds and caches triangle indices and face block bounds. |
| [viewer/tests/](viewer/tests/), [tests/test_aws_lidar.py](tests/test_aws_lidar.py) | Viewer unit tests, and separate AWS tests using a fake S3 connection. |
| [viewer/downloads.py](viewer/downloads.py), [viewer/tests/test_downloads.py](viewer/tests/test_downloads.py) | Provider registry, background download worker, USGS TNMAccess implementation, and simulated HTTP tests. |
| [viewer/aws_credentials.py](viewer/aws_credentials.py) | Environment-first AWS credential resolution, AWS CLI browser sign-in commands, and the local profile preference. |
| [aws_lidar.py](aws_lidar.py) | Standard-library Requester Pays backend with SigV4, quoted downloads, and persistent SQLite usage. |

## Viewer data flow and invariants

1. **Open.** Startup catalogs LAS/LAZ files from the active source folders
   and opens the largest compatible CRS group. A CLI file path opens
   that file explicitly. The active folder holds downloads and its generated
   cache by default. Multi-select uses a worker to read headers and CRS
   metadata before decoding points. The first readable compatible file establishes the
   scene origin and initial view. A multi-tile scene requires matching
   horizontal and vertical CRS metadata. There is no reprojection during
   tile loading.
2. **Prepare.** `tile_worker` streams LAS/LAZ into a source-order cache of
   16-byte GPU-ready vertices, then orders a second copy by XY grid block.
   It sends JSON lines with progress or a result to Qt's `TileLoader`.
   Keep preparation and source-record reads outside the Qt event loop.
   The default cache is `downloads/.cache/full-resolution/`. Cache keys identify the
   resolved source path, size, modification time, and schema version.
3. **Draw.** TerrainViewport uploads a tile's spatially ordered vertices
   into a VBO and shares the depth buffer across the tiles drawn in a
   frame. Each tile stores coordinates relative to its own origin. Scene
   offsets translate those coordinates before projection. With multiple
   tiles, a neighborhood centered on the vantage limits residency to
   four tiles and rendering is clipped to one tile width horizontally.
   Frustum and range culling skip blocks. Neighbor preparation is lazy.
   Closing or evicting a tile releases its GPU resources, and closing the
   original tile keeps the scene frame while other tiles remain.
4. **Pick and inspect.** PointPicker uses the same block bounds,
   projection, and visibility constraints as the point renderer.
   ScenePicker compares hits across resident tiles. Source-row indices map
   reordered vertices back to the original LAS/LAZ record so inspection
   retains precise XYZ and extra fields. WGS 84 coordinates are displayed
   and copied latitude first. Elevation stays in source units. Keep
   tile-local points, the scene origin, and projected CRS coordinates
   distinct.
5. **Triangulate.** The mesh worker operates on one tile's spatially
   ordered vertices and indexes back into that same order. It runs
   overlapping block Delaunay in XY and keeps the lowest return at
   duplicate XY positions. The first pass applies edge limits in 3D.
   The steep-face pass applies the limits in XY and grows from edges
   shared by exactly one face, with an edge capacity of two. Face
   generation is independent of class. Rendering applies the majority
   class, or the rarest class in the tile when all three differ.
   Reuse depends on the source cache, mesh format version, and normalized
   mesh settings. The global faces toggle renders each ready tile's own
   mesh and keeps other tiles in point mode.
6. **Navigate.** The scene uses a fixed 90° horizontal field of view.
   Movement changes camera position or angles. Translation scales with
   distance to a center return, preferring the nearest return to the
   vantage within the configured screen-center radius. The overview's
   **Jump to tile** uses the same top-view fit as the keyboard shortcut
   for the clicked tile's bounds.

## Working environment and verification

Run these commands from the repository root. The lockfile pins packages for
the independent viewer environment. Terrain does not depend on the
`from_scratch_sinkholes` environment or the local `.venv/`.

```sh
pixi install --locked --manifest-path viewer/pixi.toml
pixi run --locked --manifest-path viewer/pixi.toml test-viewer
python3 -m unittest discover -s tests
./viewer/run-native.sh --help
```

Qt owns the normal desktop OpenGL context. SDL2 is used by the
`--offscreen --benchmark` path. Use a real desktop context to validate
Qt presentation and interaction speed. Use the SDL2 benchmark to check
renderer behavior without a desktop. Rendering and mesh generation are
separate measurements, and software OpenGL results should be identified
as such.

The download dialog populates its method dropdown from the provider
registry. Providers accept WGS 84 bounding boxes, return tile metadata,
and download selected tiles to a chosen directory with a progress
callback. The Qt process calls the worker with the selected provider key.
NavigationDownloads uses the same worker when the camera moves outside
the scene's tile bounds, after checking the local tile index through
the PDAL worker. The local index stores source bounds and uses the
scene's horizontal and vertical CRS to compare projected coordinates.
It checks results against the current camera
position and appends compatible tiles to the existing scene after
confirmation, using the usual neighbor loader for GPU residency.
The free TNMAccess provider needs no credentials. The Requester Pays
provider uses the same catalog for spatial queries and supports exact
object keys independently of that catalog. It calls the S3 backend only
after approval. Keep the approved size check before GET and reserve budget
before every signed request. Method preferences and the usage ledger are
stored under the user's Terrain config directory.

The AWS panel in Download options uses the AWS CLI for console or Identity
Center browser sign-in. Only the selected profile name is stored by Terrain.
Resolve credentials on demand and keep them in worker memory. The worker
used by **Use credentials** reports the source and expiration only.

For AWS work, use the fake opener in the existing tests to verify request
signing, reservations, and downloads. Keep credentials out of logs and
persistent state. Preserve reserve-before-request accounting, including
reservations for failed or interrupted requests. The ledger is local,
so test runs should use a temporary state directory.

Local LAS/LAZ files, derived caches, environments, and the user's cave
coordinates belong outside version control unless the owner chooses to
publish a specific dataset. Keep the repository root available for
future data and modeling code, independent of the viewer package.
