"""Bounded reader for WSJT-X UDP schemas 2/3 (Qt big-endian wire format)."""
import math
import re
import struct
from core import grid_location

MAGIC = 0xADBCCBDA


class Reader:
    def __init__(self, data):
        if len(data) > 65507: raise ValueError('Oversized UDP packet')
        self.data, self.offset = data, 0

    def take(self, fmt):
        size = struct.calcsize('>' + fmt)
        if self.offset + size > len(self.data): raise ValueError('Truncated UDP packet')
        result = struct.unpack_from('>' + fmt, self.data, self.offset)[0]
        self.offset += size
        return result

    def text(self, limit=4096):
        size = self.take('I')
        if size == 0xffffffff: return ''
        if size > limit or self.offset + size > len(self.data): raise ValueError('Invalid UDP string')
        result = self.data[self.offset:self.offset+size].decode('utf-8')
        self.offset += size
        return result

    def flag(self, optional=False):
        if optional and self.offset == len(self.data): return False
        result = self.take('B')
        if result not in (0, 1): raise ValueError('Invalid UDP flag')
        return bool(result)


def parse_datagram(data):
    r = Reader(data)
    if r.take('I') != MAGIC: raise ValueError('Not a WSJT-X packet')
    schema, kind = r.take('I'), r.take('I')
    if schema not in (2, 3): raise ValueError('Unsupported UDP schema')
    identity = r.text(128)
    if not identity: raise ValueError('Missing WSJT-X instance ID')
    packet = dict(schema=schema, kind=kind, identity=identity)
    if kind in (0, 3, 6): return packet  # heartbeat, clear, close
    if kind == 1:
        packet.update(frequency=r.take('Q'), mode=r.text(32), dx_call=r.text(128))
        r.text(128); r.text(32)  # report, tx mode
        r.flag(); r.flag(); r.flag()
        r.take('I'); r.take('I')  # receive/transmit audio offsets
        packet.update(de_call=r.text(128), de_grid=r.text(16), dx_grid=r.text(16))
    elif kind in (2, 10):
        packet.update(new=r.flag(), time=r.take('I'), snr=r.take('i'), dt=r.take('d'))
        if not math.isfinite(packet['dt']) or packet['time'] >= 86400000:
            raise ValueError('Invalid decode timing')
        if kind == 2:
            packet.update(offset=r.take('I'), mode=r.text(32), message=r.text(1024),
                          low_confidence=r.flag(optional=True), off_air=r.flag(optional=True))
        else:
            packet.update(frequency=r.take('Q'), drift=r.take('i'), call=r.text(128), grid=r.text(16))
            packet['power'] = r.take('i'); packet['off_air'] = r.flag(optional=True)
    else:
        return None  # never interpret Reply, HaltTx, FreeText or other control messages
    return packet


def heartbeat_reply(identity, schema):
    def text(value):
        raw = value.encode('utf-8')
        return struct.pack('>I', len(raw)) + raw
    return (struct.pack('>III', MAGIC, schema, 0) + text(identity) + struct.pack('>I', 3)
            + text('WSJTX-Log-Viewer') + text(''))


def callsign(token):
    token = token.strip('<>').upper()
    if not 3<=len(token)<=32:return ''
    if token in {'RR73', 'RRR', '73', 'TU73'} or grid_location(token): return ''
    if not re.fullmatch(r'[A-Z0-9]+(?:/[A-Z0-9]+)*', token): return ''
    return token if any(c.isdigit() for c in token) and any(c.isalpha() for c in token) else ''


def decoded_senders(message):
    """Use the transmitting callsign, not the first/addressed callsign."""
    result = []
    for fragment in message.upper().split(';')[:8]:
        tokens = fragment.split()
        if len(tokens) < 2: continue
        grid = tokens[-1] if tokens[-1]!='RR73' and grid_location(tokens[-1]) else ''
        if tokens[0] in ('CQ', 'QRZ', 'DE'):
            candidates = tokens[1:-1] if grid else tokens[1:]
            sender = next((callsign(t) for t in candidates if callsign(t)), '')
        elif len(tokens) >= 3 and callsign(tokens[0]):
            sender = callsign(tokens[1])
        else:
            sender = ''
        if sender and (sender, grid) not in result: result.append((sender, grid))
    return result
