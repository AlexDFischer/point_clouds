"""Read the viewer configuration without importing Qt or PDAL."""
from pathlib import Path
import subprocess
import sys


SIDEBAR_SECTIONS = (
    'classifications', 'tile_overview', 'coordinates', 'jump_to_point', 'selected_point', 'triangulation',
    'navigation',
)

MESH_DEFAULTS = {'max_edge_length': 2., 'edge_spacing_ratio': 1.8, 'spacing_neighbors': 6}


def read_settings(path):
    import yaml

    try:
        content = yaml.safe_load(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise ValueError(f'Could not load {path.name}: {error}') from error
    if not isinstance(content, dict):
        raise ValueError(f'{path.name} requires a settings mapping.')
    return content


def default_tile(content, path):
    value = content.get('default_point_cloud')
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{path.name} requires a default_point_cloud path.')
    return path.parent / Path(value).expanduser()


def sidebar_sections(content, path):
    entries = content.get('sidebar_sections', [])
    if not isinstance(entries, list):
        raise ValueError(f'{path.name}: sidebar_sections must be a list.')
    configured = {}
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict) or entry.keys() - {'section', 'expanded'}:
            raise ValueError(f'{path.name}: sidebar_sections entry {index} needs a section and optional expanded flag.')
        section = entry.get('section')
        if section not in SIDEBAR_SECTIONS:
            raise ValueError(f'{path.name}: unknown sidebar section {section!r} in entry {index}.')
        if section in configured:
            raise ValueError(f'{path.name}: sidebar section {section!r} appears more than once.')
        expanded = entry.get('expanded', True)
        if not isinstance(expanded, bool):
            raise ValueError(f'{path.name}: expanded must be true or false for sidebar section {section!r}.')
        configured[section] = expanded
    for section in SIDEBAR_SECTIONS:
        configured.setdefault(section, True)
    return tuple(configured.items())


def mesh_settings(content, source):
    values = content.get('triangulation', {})
    if not isinstance(values, dict) or values.keys() - MESH_DEFAULTS.keys():
        raise ValueError(f'{source}: triangulation must contain only {", ".join(MESH_DEFAULTS)}.')
    result = {**MESH_DEFAULTS, **values}
    for key in ('max_edge_length', 'edge_spacing_ratio'):
        value = result[key]
        if type(value) not in (int, float) or not 0 < value <= sys.float_info.max:
            raise ValueError(f'{source}: triangulation.{key} must be a finite positive number.')
        result[key] = float(value)
    if result['edge_spacing_ratio'] < 1:
        raise ValueError(f'{source}: triangulation.edge_spacing_ratio must be at least 1.')
    count = result['spacing_neighbors']
    if type(count) is not int or count < 1:
        raise ValueError(f'{source}: triangulation.spacing_neighbors must be a positive integer.')
    return result

def headless_default_tile(path):
    try:
        return default_tile(read_settings(path), path)
    except ModuleNotFoundError as error:
        if error.name != 'yaml':
            raise

    # The PDAL interpreter may lack PyYAML when the desktop interpreter is separate.
    for python in ('python3', '/usr/bin/python3'):
        try:
            result = subprocess.run([python, str(Path(__file__).resolve()), str(path)],
                                    capture_output=True, text=True)
        except FileNotFoundError:
            continue
        if result.returncode == 0:
            return Path(result.stdout.removesuffix('\n'))
        if result.returncode == 1:
            raise ValueError(result.stderr.strip())
    raise ValueError(f'PyYAML is required to read {path.name}; install it or pass a tile path.')


if __name__ == '__main__':
    try:
        config = Path(sys.argv[1])
        print(default_tile(read_settings(config), config))
    except ModuleNotFoundError:
        sys.exit(2)
    except (ValueError, OSError, RuntimeError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
