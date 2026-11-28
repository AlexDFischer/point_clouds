# Cave entrance detection in LiDAR

This project explores using point-cloud foundation models to identify cave
entrances in LiDAR data.

- [viewer/](viewer/) contains Terrain, the native LAS/LAZ viewer, its settings,
  and its tests. Run it from the repository root with `./viewer/run-native.sh`.
  See the [viewer documentation](viewer/README.md) for setup and controls.
- `point_clouds/` holds local LAS/LAZ inputs. Generated viewer caches live
  under `.cache/full-resolution/`.
- [aws_lidar.py](aws_lidar.py) is the reusable USGS Requester Pays backend
  with local usage limits. Its tests live in [tests/](tests/).
