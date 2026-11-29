#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -z "${POINT_CLOUD_PYTHON:-}${POINT_CLOUD_QT_PYTHON:-}${POINT_CLOUD_PDAL_PYTHON:-}" ]]; then
  pixi_bin=$(command -v pixi || true)
  if [[ -z "$pixi_bin" && -x "${PIXI_HOME:-$HOME/.pixi}/bin/pixi" ]]; then
    pixi_bin="${PIXI_HOME:-$HOME/.pixi}/bin/pixi"
  fi
  if [[ -n "$pixi_bin" ]]; then
    exec "$pixi_bin" run --locked --manifest-path viewer/pixi.toml -- terrain "$@"
  fi
fi

pdal_python=
for candidate in "${POINT_CLOUD_PDAL_PYTHON:-}" "${POINT_CLOUD_PYTHON:-}" "$PWD/viewer/.cache/pdal-env/bin/python" "$PWD/.venv/bin/python" python3; do
  if [[ -n "$candidate" ]] && "$candidate" -c 'import numpy, pdal' 2>/dev/null; then
    pdal_python=$(command -v "$candidate")
    break
  fi
done
if [[ -z "$pdal_python" ]]; then
  printf '%s\n' 'Install the viewer Pixi environment or set POINT_CLOUD_PDAL_PYTHON. See viewer/README.md.' >&2
  exit 1
fi
export POINT_CLOUD_PDAL_PYTHON="$pdal_python"

for option in "$@"; do
  if [[ "$option" == "--prepare-only" || "$option" == "--offscreen" || "$option" == "--help" || "$option" == "-h" ]]; then
    exec "$pdal_python" -m viewer.native_viewer "$@"
  fi
done

for candidate in "${POINT_CLOUD_QT_PYTHON:-}" "${POINT_CLOUD_PYTHON:-}" "$PWD/.venv/bin/python" "$pdal_python" /usr/bin/python3 python3; do
  if [[ -n "$candidate" ]] && "$candidate" -c 'import numpy, yaml, importlib.util; assert any(importlib.util.find_spec(name) for name in ("PySide6", "PyQt6"))' 2>/dev/null; then
    exec "$candidate" -m viewer.native_viewer "$@"
  fi
done
printf '%s\n' 'A Python environment with NumPy, PyYAML, and PySide6 or PyQt6 is required. See viewer/README.md.' >&2
exit 1
