"""Read the public header shared by LAS and LAZ files."""
import struct


def header(path):
    with path.open('rb') as f:
        raw = f.read(375)
    if raw[:4] != b'LASF' or len(raw) < 227:
        raise ValueError('Invalid LAS header')
    count = struct.unpack_from('<I', raw, 107)[0]
    if raw[25] >= 4 and len(raw) >= 375:
        count = struct.unpack_from('<Q', raw, 247)[0] or count
    maxx, minx, maxy, miny, maxz, minz = struct.unpack_from('<6d', raw, 179)
    return dict(name=path.name, count=count, bytes=path.stat().st_size,
                bounds=[minx, miny, minz, maxx, maxy, maxz], version=f'{raw[24]}.{raw[25]}')
