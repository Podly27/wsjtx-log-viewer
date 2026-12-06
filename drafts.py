"""Durable temporary edits, rebased onto unchanged QSOs while WSJT-X appends."""
import hashlib
import json
import os
import tempfile
from pathlib import Path
from core import parse_adi
from editing import validate, logger_running, record_spans
from datetime import datetime
from uuid import uuid4


def decode(data):
    try:
        return data.decode('utf-8-sig'), 'utf-8', b'\xef\xbb\xbf' if data.startswith(b'\xef\xbb\xbf') else b''
    except UnicodeDecodeError:
        return data.decode('latin-1'), 'latin-1', b''


def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name, dir=str(path.parent))
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def patched(base, changes):
    record = dict(base)
    for key, text in changes.items():
        if text or key in record:
            record[key] = (text, record.get(key, ('', ''))[1])
    return record


class DraftStore:
    def __init__(self, source, directory):
        self.source = Path(source).resolve()
        key = hashlib.sha256(str(self.source).encode()).hexdigest()
        self.path = Path(directory) / (key + '.pending.json')
        self.entries = []
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if data.get('source') != str(self.source): raise ValueError('Temporary edits belong to another log.')
            for entry in data['entries']:
                entry['base'] = {k: tuple(v) for k, v in entry['base'].items()}
            self.entries = data['entries']
        self.conflicts = []

    def persist(self):
        if not self.entries:
            self.path.unlink(missing_ok=True)
            return
        atomic_write(self.path, json.dumps({'source': str(self.source), 'entries': self.entries}, ensure_ascii=False).encode('utf-8'))

    def overlay(self, records):
        result = list(records); changed = {}; origins = {id(r): i for i, r in enumerate(result)}
        self.conflicts = []
        for entry in self.entries:
            matches = [i for i, r in enumerate(records) if r == entry['base']]
            ordinal = entry['ordinal']
            if ordinal >= len(matches):
                self.conflicts.append(entry)
                continue
            index = matches[ordinal]
            updated = patched(records[index], entry['changes'])
            result[index] = updated
            origins[id(updated)] = index
            changed[id(updated)] = set(entry['changes'])
        return result, changed, origins

    def stage(self, records, index, fields):
        validate(fields)
        base = records[index]
        ordinal = sum(r == base for r in records[:index])
        changes = {key: text for key, text in fields.items() if text != base.get(key, ('', ''))[0]}
        replacement = [e for e in self.entries if not (e['base'] == base and e['ordinal'] == ordinal)]
        if changes: replacement.append({'base': dict(base), 'ordinal': ordinal, 'changes': changes})
        previous = self.entries
        self.entries = replacement
        try: self.persist()
        except OSError:
            self.entries = previous
            raise

    def discard(self):
        self.path.unlink(missing_ok=True)
        self.entries = []; self.conflicts = []

    def commit(self, check_logger=None):
        check_logger = check_logger or logger_running
        if not self.entries: return None
        if check_logger(): raise RuntimeError('WSJT-X is running. Close it before overwriting the original log.')
        snapshot = self.source.read_bytes()
        text, encoding, bom = decode(snapshot)
        records = parse_adi(text)
        updated, changed, origins = self.overlay(records)
        if self.conflicts:
            raise RuntimeError('An edited QSO changed or disappeared in the original log. Temporary edits were kept. Export is paused until this conflict is resolved or the edits are discarded.')
        spans = record_spans(text)
        if len(spans) != len(records): raise RuntimeError('Cannot identify the original QSOs safely.')
        for index in reversed(range(len(records))):
            if id(updated[index]) not in changed: continue
            raw = ' '.join('<{}:{}{}>{}'.format(k, len(v), ':' + t if t else '', v)
                           for k, (v, t) in updated[index].items()) + ' <EOR>'
            start, end = spans[index]
            text = text[:start] + raw + text[end:]
        data = bom + text.encode(encoding)
        backup = self.source.with_name(self.source.name + '.backup-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid4().hex[:6])
        with backup.open('xb') as stream: stream.write(snapshot)
        descriptor, temporary = tempfile.mkstemp(prefix='.' + self.source.name, dir=str(self.source.parent))
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(data); stream.flush(); os.fsync(stream.fileno())
            os.chmod(temporary, self.source.stat().st_mode & 0o777)
            if check_logger() or self.source.read_bytes() != snapshot:
                raise RuntimeError('WSJT-X started or the log changed. The original was not overwritten; temporary edits were kept.')
            os.replace(temporary, self.source)
        finally:
            if os.path.exists(temporary): os.unlink(temporary)
        self.discard()
        return backup
