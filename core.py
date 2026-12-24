"""Length-aware ADI parsing and UTC/calendar filters. No GUI dependencies."""
import calendar
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

TAG = re.compile(r'<([^<>]+)>')

def parse_adi(text):
    records, current, pos = [], {}, 0
    while True:
        match = TAG.search(text, pos)
        if not match:
            break
        spec = match.group(1).split(':')
        name = spec[0].upper()
        pos = match.end()
        if name == 'EOH':
            current = {}
        elif name == 'EOR':
            if current:
                records.append(current)
            current = {}
        elif len(spec) >= 2 and spec[1].isdigit():
            length = int(spec[1])
            if pos + length > len(text):
                break  # WSJT-X may still be writing the final record.
            current[name] = (text[pos:pos + length], spec[2] if len(spec) > 2 else '')
            pos += length
        else:
            raise ValueError('Invalid ADI field: ' + match.group(0))
    return records  # Incomplete trailing records are never displayed/exported.

def value(record, key):
    return record.get(key, ('', ''))[0]

def qso_date(record):
    try:
        return datetime.strptime(value(record, 'QSO_DATE'), '%Y%m%d').date()
    except ValueError:
        return None

def filtered(records, period='All', band='All bands', now=None, callsign=''):
    callsign = callsign.strip().upper()
    today = (now or datetime.now(timezone.utc)).date()
    start = None
    if period == 'Today':
        start = today
    elif period == 'Last 7 days':
        start = today - timedelta(days=6)
    elif period in ('Last month', 'Last year'):
        year, month = today.year, today.month
        if period == 'Last month':
            month -= 1
            if not month:
                year, month = year - 1, 12
        else:
            year -= 1
        start = today.replace(year=year, month=month, day=min(today.day, calendar.monthrange(year, month)[1]))
    return [r for r in records if (not callsign or callsign in value(r,'CALL').upper())
            and (band == 'All bands' or value(r, 'BAND').lower() == band.lower())
            and (start is None or (qso_date(r) is not None and start <= qso_date(r) <= today))]

def export_adi(records):
    lines = ['WSJT-X Log Viewer export', '<ADIF_VER:5>3.1.0 <PROGRAMID:17>WSJT-X Log Viewer <EOH>']
    for record in records:
        lines.append(' '.join('<{}:{}{}>{}'.format(k, len(v), ':' + t if t else '', v)
                              for k, (v, t) in record.items()) + ' <EOR>')
    return '\n'.join(lines) + '\n'

def grid_location(grid):
    grid = grid.upper().strip()
    if not re.fullmatch(r'[A-R]{2}[0-9]{2}(?:[A-X]{2}(?:[0-9]{2})?)?', grid):
        return None
    lon = (ord(grid[0]) - 65) * 20 - 180 + int(grid[2]) * 2
    lat = (ord(grid[1]) - 65) * 10 - 90 + int(grid[3])
    dx, dy = 2., 1.
    if len(grid) >= 6:
        dx, dy = 2 / 24, 1 / 24
        lon += (ord(grid[4]) - 65) * dx
        lat += (ord(grid[5]) - 65) * dy
    if len(grid) == 8:
        dx, dy = dx / 10, dy / 10
        lon += int(grid[6]) * dx
        lat += int(grid[7]) * dy
    return lon + dx / 2, lat + dy / 2

class LogReader:
    """Poll identity and metadata; tolerate append, replacement, deletion and truncation."""
    def __init__(self, path):
        self.path = Path(path)
        self.signature = None

    def read_if_changed(self, force=False):
        stat = self.path.stat()
        signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        if not force and signature == self.signature:
            return None
        data = self.path.read_bytes()
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = data.decode('latin-1')
        records = parse_adi(text)
        after = self.path.stat()
        if (after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns) != signature:
            return None
        self.signature = signature
        return records
