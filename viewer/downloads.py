"""Point-cloud download providers and the worker used by Terrain's download dialog."""
import argparse
from dataclasses import asdict, dataclass
import hashlib
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import re
import signal
import tempfile
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .las_header import header


class DownloadError(ValueError):
    pass


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class DownloadTile:
    name: str
    locator: str
    size: int | None = None
    title: str = ''
    bounds: tuple[float, float, float, float] | None = None


def search_bounds(lon, lat, distance_km):
    """Return WGS 84 boxes for a small square about a point, splitting at ±180°."""
    dy = math.degrees(distance_km / 6371.0088)
    south, north = max(-90., lat - dy), min(90., lat + dy)
    dx = min(180., dy / max(math.cos(math.radians(max(abs(south), abs(north)))), 1e-12))
    if dx == 180:
        return [(-180., south, 180., north)]
    west, east = lon - dx, lon + dx
    if west < -180:
        return [(west + 360, south, 180., north), (-180., south, east, north)]
    if east > 180:
        return [(west, south, 180., north), (-180., south, east - 360, north)]
    return [(west, south, east, north)]


def contains_wgs84(bounds, lon, lat):
    west, south, east, north = bounds
    inside_lon = west <= lon <= east if west <= east else lon >= west or lon <= east
    return inside_lon and south <= lat <= north


def covering_tiles(tiles, position, query, open_names, ignored):
    """List unopened matches for the current position, with confirmed bounds first."""
    candidates = [tile for tile in tiles if tile['name'] not in open_names and tile['locator'] not in ignored]
    matches = [tile for tile in candidates
               if tile['bounds'] is not None and contains_wgs84(tile['bounds'], *position)]
    if any(contains_wgs84(box, *position) for box in query):
        matches.extend(tile for tile in candidates if tile['bounds'] is None)
    return matches


def public_url(url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ''
        official = host.endswith(('.usgs.gov', '.nationalmap.gov'))
        staged = re.fullmatch(r'prd-tnm\.s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com', host)
        path_style = (re.fullmatch(r's3(?:[.-][a-z0-9-]+)?\.amazonaws\.com', host)
                      and parsed.path.startswith('/prd-tnm/'))
        if (parsed.scheme == 'https' and (official or staged or path_style)
                and parsed.username is None and parsed.port in (None, 443)):
            return parsed
    except ValueError:
        pass
    raise DownloadError('USGS returned an unsupported download address.')


class PublicRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class USGSPublic:
    """Lidar Point Cloud products from The National Map and their public HTTPS links."""
    label = 'USGS National Map (free)'
    products = 'https://tnmaccess.nationalmap.gov/api/v1/products'
    page_size = 100
    result_limit = 300

    def __init__(self, opener=None):
        self.opener = opener if opener is not None else build_opener(PublicRedirects())
        self.claimed_paths = {}

    def open(self, url):
        public_url(url)
        request = Request(url, headers={'User-Agent': 'Terrain LiDAR viewer', 'Accept-Encoding': 'identity'})
        try:
            return self.opener.open(request, timeout=25)
        except HTTPError as error:
            error.close()
            raise DownloadError(f'USGS returned HTTP {error.code}. Try again later.') from None
        except (URLError, TimeoutError, HTTPException):
            raise DownloadError('Could not reach the USGS public service. Try again later.') from None

    def search(self, bounds):
        files = {}
        scanned = 0
        for index, (west, south, east, north) in enumerate(bounds):
            offset = 0
            while scanned < self.result_limit:
                limit = min(self.page_size, self.result_limit - scanned)
                params = urlencode({
                    'bbox': ','.join(f'{value:.9f}' for value in (west, south, east, north)),
                    'datasets': 'Lidar Point Cloud (LPC)', 'prodFormats': 'LAS,LAZ',
                    'max': limit, 'offset': offset, 'outputFormat': 'JSON',
                })
                with self.open(f'{self.products}?{params}') as response:
                    raw = response.read(8 * 1024**2 + 1)
                try:
                    page = json.loads(raw) if len(raw) <= 8 * 1024**2 else None
                except (ValueError, UnicodeError):
                    page = None
                if not isinstance(page, dict) or not isinstance(page.get('items'), list):
                    raise DownloadError('USGS returned an unreadable search result. Try again later.')
                items = page['items']
                if not items:
                    break
                for item in items[:limit]:
                    tile = self.parse_tile(item)
                    if tile is not None:
                        files.setdefault(tile.locator, tile)
                offset += len(items)
                scanned += min(len(items), limit)
                total = byte_count(page.get('total'))
                if scanned >= self.result_limit:
                    more = index + 1 < len(bounds) or total is None or offset < total or len(items) > limit
                    return list(files.values()), more
                if total is not None and offset >= total:
                    break
                if total is None and len(items) < limit:
                    break
        return list(files.values()), False

    @staticmethod
    def parse_tile(item):
        if not isinstance(item, dict) or not isinstance(item.get('downloadURL'), str):
            return None
        try:
            url = item['downloadURL'].replace(' ', '%20')
            if url.startswith('http://'):
                url = 'https://' + url.removeprefix('http://')
            filename = unquote(public_url(url).path.rsplit('/', 1)[-1])
        except DownloadError:
            return None
        if ('/' in filename or '\\' in filename or any(ord(char) < 32 for char in filename)
                or len(filename.encode('utf-8')) > 220 or Path(filename).suffix.lower() not in {'.las', '.laz'}):
            return None
        box = item.get('boundingBox')
        bounds = None
        if isinstance(box, dict):
            try:
                west, south, east, north = (float(box[key]) for key in ('minX', 'minY', 'maxX', 'maxY'))
                if -180 <= west <= 180 and -180 <= east <= 180 and -90 <= south < north <= 90 and west != east:
                    bounds = west, south, east, north
            except (KeyError, TypeError, ValueError):
                pass
        return DownloadTile(filename, url, byte_count(item.get('sizeInBytes')) or None,
                            str(item.get('title') or ''), bounds)

    def download(self, tile, directory, progress):
        canonical = self.parse_tile({'downloadURL': tile.locator})
        if canonical is None or (tile.name, tile.locator) != (canonical.name, canonical.locator):
            raise DownloadError('Invalid USGS tile metadata.')
        destination = directory / tile.name
        if os.path.lexists(destination):
            if self.claimed_paths.get(destination, tile.locator) == tile.locator and valid_file(destination, tile.size):
                self.claimed_paths[destination] = tile.locator
                return destination
            suffix = hashlib.sha256(tile.locator.encode()).hexdigest()[:12]
            destination = destination.with_name(f'{destination.stem}-{suffix}{destination.suffix}')
            if os.path.lexists(destination):
                if valid_file(destination, tile.size):
                    self.claimed_paths[destination] = tile.locator
                    return destination
                raise DownloadError(f'An existing file conflicts with {destination.name}.')

        temporary = None
        try:
            with self.open(tile.locator) as response:
                if response.status != 200:
                    raise DownloadError(f'USGS returned HTTP {response.status}.')
                length = byte_count(response.headers.get('Content-Length'))
                if length is not None and tile.size is not None and length != tile.size:
                    raise DownloadError('The file size differs from the USGS catalog. Search again to refresh it.')
                total = length if length is not None else tile.size
                received, last_update = 0, monotonic()
                progress(0, total)
                with tempfile.NamedTemporaryFile(dir=directory, prefix='.terrain-', suffix='.part',
                                                 delete=False) as output:
                    temporary = Path(output.name)
                    while chunk := response.read(256 * 1024):
                        received += len(chunk)
                        if total is not None and received > total:
                            raise DownloadError('USGS sent more data than the declared file size.')
                        output.write(chunk)
                        if monotonic() - last_update >= .2:
                            progress(received, total)
                            last_update = monotonic()
            if not valid_file(temporary, total):
                raise DownloadError('The received file is incomplete or has an invalid LAS/LAZ header.')
            try:
                os.link(temporary, destination)
            except FileExistsError:
                if not valid_file(destination, total):
                    raise DownloadError(f'An existing file conflicts with {destination.name}.') from None
            progress(received, total)
            self.claimed_paths[destination] = tile.locator
            return destination
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def byte_count(value):
    try:
        count = int(str(value))
        return count if count >= 0 else None
    except ValueError:
        return None


def valid_file(path, size):
    try:
        if path.is_symlink() or not path.is_file():
            return False
        info = header(path)
        with path.open('rb') as source:
            source.seek(96)
            data_start = int.from_bytes(source.read(4), 'little')
        return (info['count'] > 0 and 227 <= data_start < info['bytes']
                and (size is None or info['bytes'] == size))
    except (OSError, ValueError):
        return False


# Providers expose a label, search(bounds) -> (tiles, truncated), and
# download(tile, directory, progress) -> Path. Credentials and transport are provider-specific.
PROVIDERS = {'usgs-public': USGSPublic}


def send(**message):
    print(json.dumps(message), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('provider', choices=PROVIDERS)
    parser.add_argument('operation', choices=('search', 'download'))
    parser.add_argument('values', nargs='+')
    args = parser.parse_args()

    def stop(signum, frame):
        raise Cancelled()

    signal.signal(signal.SIGTERM, stop)
    paths, errors, completed = [], [], {}
    try:
        provider = PROVIDERS[args.provider]()
        if args.operation == 'search':
            tiles, truncated = provider.search(json.loads(args.values[0]))
            send(tiles=[asdict(tile) for tile in tiles], truncated=truncated)
        else:
            directory = Path(args.values[0]).expanduser().resolve()
            directory.mkdir(parents=True, exist_ok=True)
            for value in args.values[1:]:
                tile = DownloadTile(**json.loads(value))
                def progress(received, total):
                    send(stage=f'Downloading {tile.name} (bytes)', count=received, total=total or 0)

                try:
                    path = str(provider.download(tile, directory, progress))
                    paths.append(path)
                    completed[path] = tile.locator
                except (ValueError, OSError, HTTPException) as error:
                    errors.append(f'{tile.name}: {error}')
            send(paths=paths, errors=errors, completed=completed)
        return 0
    except Cancelled:
        send(cancelled=True, paths=paths, errors=errors, completed=completed)
        return 0
    except (ValueError, OSError, HTTPException) as error:
        send(error=str(error))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
