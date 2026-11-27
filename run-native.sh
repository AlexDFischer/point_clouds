#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
for candidate in "${POINT_CLOUD_PYTHON:-}" "$PWD/.venv/bin/python" "$HOME/.conda/envs/from_scratch_sinkholes/bin/python" python3; do
  if [[ -n "$candidate" ]] && "$candidate" -c 'import numpy, pdal' 2>/dev/null; then
    exec "$candidate" native_viewer.py "$@"
  fi
done
printf '%s\n' 'A Python environment with NumPy and PDAL is required. See README.md.' >&2
exit 1
