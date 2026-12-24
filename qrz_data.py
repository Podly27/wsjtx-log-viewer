"""QRZ profile enrichment kept separate from QSO records and upload receipts."""
import math
from core import grid_location, value

PROFILE_SCHEMA = 2
COARSE_SOURCES = {'dxcc', 'state', 'zip', 'none'}


def normalized_grid(text):
    grid = str(text or '').strip().upper()
    return grid if grid_location(grid) else ''


def coordinates_grid(lon, lat, length=8):
    """Maidenhead cell containing coordinates; do not imply survey accuracy."""
    if length not in (4, 6, 8) or not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError('Invalid coordinates or locator length.')
    x, y = min(lon + 180, math.nextafter(360., 0.)), min(lat + 90, math.nextafter(180., 0.))
    a, b = min(17, int(x / 20)), min(17, int(y / 10))
    x, y = x - a * 20, y - b * 10
    c, d = min(9, int(x / 2)), min(9, int(y))
    result = chr(65+a) + chr(65+b) + str(c) + str(d)
    if length >= 6:
        x, y = (x - c * 2) * 12, (y - d) * 24
        e, f = min(23, int(x)), min(23, int(y))
        result += chr(65+e) + chr(65+f)
        if length == 8:
            result += str(min(9, int((x-e)*10))) + str(min(9, int((y-f)*10)))
    return result


def coordinates(profile):
    try:
        lon, lat = float(profile['lon']), float(profile['lat'])
        if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
            return None
        if profile.get('source', '').lower() in COARSE_SOURCES:
            return None
        return lon, lat
    except (KeyError, ValueError, TypeError):
        return None


def profile_grid(profile):
    if profile.get('source', '').lower() in COARSE_SOURCES:
        return ''
    grid = normalized_grid(profile.get('grid', ''))
    position = coordinates(profile)
    if profile.get('source', '').lower() == 'grid' and grid:
        return grid
    if position:
        precision = 8 if profile.get('source', '').lower() == 'user' else 4 if profile.get('source', '').lower() == 'grid' else 6
        derived = coordinates_grid(*position, precision)
        if not grid or (len(derived) > len(grid) and derived.startswith(grid)):
            return derived
    return grid


def profile_from_response(data, requested):
    station = data.get('Callsign', {})
    if str(station.get('call', '')).upper() != requested.upper():
        return None
    clean = lambda text: ' '.join(str(text or '').split())[:256]
    name = clean(station.get('name_fmt')) or clean(' '.join(station.get(k, '') for k in ('fname', 'name')))
    profile = {'schema': PROFILE_SCHEMA, 'name': name, 'grid': normalized_grid(station.get('grid')),
               'source': clean(station.get('geoloc', 'QRZ profile'))}
    position = coordinates(dict(station, source=profile['source']))
    if position:
        profile['lon'], profile['lat'] = position
    profile['grid'] = profile_grid(profile)
    if profile['source'].lower() in COARSE_SOURCES:
        profile['grid'] = ''
    return profile if name or profile['grid'] or position else None


def station_details(record, profile=None):
    profile = profile or {}
    qso_grid = normalized_grid(value(record, 'GRIDSQUARE'))
    downloaded_grid = profile_grid(profile)
    # A current home profile must not relocate a historical/portable QSO.
    use_profile = bool(downloaded_grid and (not qso_grid or downloaded_grid.startswith(qso_grid)))
    grid = downloaded_grid if use_profile else qso_grid
    position = coordinates(profile) if use_profile else None
    if position and not coordinates_grid(*position, len(grid)).startswith(grid):
        position = None
    return {'name': value(record, 'NAME') or profile.get('name', ''), 'grid': grid,
            'location': position or grid_location(grid), 'qrz_location': use_profile,
            'source': profile.get('source', 'QRZ') if use_profile else 'QSO grid'}


def export_records(records, profiles):
    """Enrich a copy; exports always use four-character GRIDSQUARE values."""
    exported = []
    for record in records:
        details = station_details(record, profiles.get(value(record, 'CALL').strip().upper()))
        row = dict(record)
        if details['grid']:
            row['GRIDSQUARE'] = (details['grid'][:4], record.get('GRIDSQUARE', ('', ''))[1])
        if details['name'] and not value(record, 'NAME'):
            row['NAME'] = (details['name'], record.get('NAME', ('', ''))[1])
        exported.append(row)
    return exported
