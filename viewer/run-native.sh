#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

pdal_python=
for candidate in "${POINT_CLOUD_PDAL_PYTHON:-}" "${POINT_CLOUD_PYTHON:-}" "$PWD/.venv/bin/python" "$HOME/.conda/envs/from_scratch_sinkholes/bin/python" python3; do
  if [[ -n "$candidate" ]] && "$candidate" -c 'import numpy, pdal' 2>/dev/null; then
    pdal_python=$(command -v "$candidate")
    break
  fi
done
if [[ -z "$pdal_python" ]]; then
  printf '%s\n' 'A Python environment with NumPy and PDAL is required. See README.md.' >&2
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
printf '%s\n' 'A Python environment with NumPy, PyYAML, and PySide6 or PyQt6 is required. See README.md.' >&2
exit 1
