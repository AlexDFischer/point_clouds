# Cave entrance detection in aerial LiDAR

This project explores finding likely cave entrances in USGS aerial LiDAR.
The plan is to evaluate open-weight point-cloud foundation models and
compare classifiers trained on their features with fine-tuning. The first
deliverable is **Terrain**, a full-resolution viewer for inspecting source
data and reviewing potential training examples. Terrain currently supports
inspection, navigation, and terrain meshes. Annotation and model training
are future work.

## Get started

1. Put your `.las` or `.laz` files in `point_clouds/`, or keep them
   anywhere you can select them from the file dialog. The local point clouds
   are separate from the repository checkout.
2. Install Pixi. It creates an independent environment for Terrain on Linux.
   See the [Pixi installation page](https://pixi.prefix.dev/latest/installation/).
3. Run from the repository root.

   ```sh
   pixi install --locked --manifest-path viewer/pixi.toml
   ./viewer/run-native.sh
   ```

Terrain tries the startup file in [viewer/settings.yaml](viewer/settings.yaml).
On a fresh checkout, pass your own file path to `./viewer/run-native.sh`,
change `default_point_cloud`, or use **File → Open** when the window
appears. **Ctrl+O** can select multiple compatible tiles. Use **File →
Download point clouds** to search by location and download USGS tiles.
Use **File → Download options** to choose the free or AWS Requester Pays method.
For controls,
manual environment setup, triangulation, caches, and performance tests,
see the [Terrain viewer guide](viewer/README.md).

## Where things live

| Location | What it contains |
| --- | --- |
| [viewer/](viewer/) | Terrain, its [settings](viewer/settings.yaml), locked environment, and viewer tests. |
| `point_clouds/` | Local source LAS/LAZ files. Files here are ignored by Git. |
| `.cache/full-resolution/` | Terrain's rebuildable point, spatial index, and mesh caches. Use `--cache-dir` to put them on another disk. |
| `viewer/.pixi/` | The local environment that Pixi installs. Its manifest and lockfile are tracked. |
| [aws_lidar.py](aws_lidar.py) | The USGS Requester Pays backend, also usable from Python. |
| [AGENTS.md](AGENTS.md) | Project goals, code map, and implementation details for contributors and coding agents. |

There are no tracked labeled datasets or model checkpoints.
Viewer caches are derived from the original LAS/LAZ files and are safe to
rebuild.

## USGS Requester Pays helper

The Python module [aws_lidar.py](aws_lidar.py) can list and download LAS/LAZ
files from the `usgs-lidar` bucket in `us-west-2`. It uses the Python
standard library. You can use Requester Pays from Terrain's
**File → Download options** or call the backend from Python.

To open a local usage ledger from the repository root, start Python and run
the following. This reads local state without contacting S3.

```python
from pathlib import Path
from aws_lidar import LidarS3
from viewer.aws_credentials import config_directory

Path("point_clouds").mkdir(exist_ok=True)
lidar = LidarS3("point_clouds", config_directory())
print(lidar.status()["usage"])
```

To use environment credentials or the AWS profile selected in
**File → Download options**, use the same resolver as Terrain.

```python
from viewer.aws_credentials import resolve_credentials

lidar.connect(resolve_credentials().values)
```

- Create a `LidarS3(data_dir, state_dir)` instance with an existing directory
  for downloads, such as `point_clouds/`. The helper creates
  `state_dir/aws-usage.sqlite3` and stores usage, settings, and completed
  download metadata there. Reuse the same state directory to retain your
  usage history and limits.
- Pass an AWS access key ID, secret access key, and optional session token
  to `connect()` using the fields `access_key_id`, `secret_access_key`,
  and `session_token`. Credentials are held in memory.
- Use `list(prefix, continuation)` to browse a prefix, `quote(key)` to get
  a transfer estimate, and `download(quote_id)` to start the transfer after
  reviewing the estimate. A quote for a file already downloaded can return the local
  filename directly. Use `status()` to see jobs and `cancel(job_id)` to
  stop a running download.
- `status()["usage"]` reports estimated costs, reserved and received
  bytes, request counts, and recent events. The ledger starts with monthly
  limits of **5 GiB** and **$1 in estimated charges**, configurable through
  `ledger.configure()`. Listings and estimates can incur charges.
  The estimates and limits only cover requests through this ledger.
  Use your AWS account's billing tools to see actual charges.

## Tests

Run from the repository root.

```sh
pixi run --locked --manifest-path viewer/pixi.toml test-viewer
python3 -m unittest discover -s tests
```

The AWS tests use a simulated connection and require no credentials.
