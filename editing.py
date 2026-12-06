"""Conservative record editing: closed logger, snapshot checks, backup and atomic write."""
import csv
import io
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4
from core import TAG, parse_adi, grid_location

EDIT_FIELDS = [('CALL','Callsign'),('QSO_DATE','Date UTC (YYYYMMDD)'),('TIME_ON','Time UTC (HHMMSS)'),
               ('BAND','Band'),('FREQ','Frequency (MHz)'),('MODE','Mode'),('RST_SENT','Report sent'),
               ('RST_RCVD','Report received'),('GRIDSQUARE','Grid locator'),('NAME','Name')]

def validate(fields):
    if not re.fullmatch(r'[A-Za-z0-9/]+',fields['CALL']): raise ValueError('Enter a valid callsign.')
    if not re.fullmatch(r'\d{8}',fields['QSO_DATE']): raise ValueError('Date must be YYYYMMDD.')
    try: datetime.strptime(fields['QSO_DATE'],'%Y%m%d')
    except ValueError: raise ValueError('Enter a valid UTC date.')
    if not re.fullmatch(r'\d{4}(\d{2})?',fields['TIME_ON']): raise ValueError('Time must be HHMM or HHMMSS.')
    try: datetime.strptime(fields['TIME_ON'],'%H%M%S' if len(fields['TIME_ON'])==6 else '%H%M')
    except ValueError: raise ValueError('Enter a valid UTC time.')
    if not fields['BAND'] or not fields['MODE']: raise ValueError('Band and mode are required.')
    if fields['FREQ']:
        try:
            freq=Decimal(fields['FREQ'])
            if not freq.is_finite() or freq<=0: raise InvalidOperation
        except InvalidOperation: raise ValueError('Frequency must be a positive number in MHz.')
    if fields['GRIDSQUARE'] and grid_location(fields['GRIDSQUARE']) is None: raise ValueError('Enter a valid Maidenhead locator or leave it empty.')
    for v in fields.values():
        if any(ord(c)<32 or ord(c)>126 for c in v): raise ValueError('Edited ADI fields must use printable ASCII characters.')

def logger_running():
    if sys.platform=='win32':
        result=subprocess.run(['tasklist','/FO','CSV','/NH'],capture_output=True,text=True,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        return any(row and row[0].lower()=='wsjtx.exe' for row in csv.reader(io.StringIO(result.stdout)))
    result=subprocess.run(['pgrep','-ix','wsjtx'],capture_output=True,text=True)
    if result.returncode not in (0,1): raise RuntimeError('Cannot verify whether WSJT-X is closed.')
    return result.returncode==0

def record_spans(text):
    spans=[];start=None;pos=0
    while True:
        match=TAG.search(text,pos)
        if not match: break
        spec=match.group(1).split(':');name=spec[0].upper();pos=match.end()
        if name=='EOH': start=None
        elif name=='EOR':
            if start is not None: spans.append((start,pos))
            start=None
        elif len(spec)>=2 and spec[1].isdigit():
            if start is None:start=match.start()
            pos+=int(spec[1])
    return spans

def save_record(path,snapshot,index,fields,check_logger=logger_running):
    validate(fields)
    if check_logger(): raise RuntimeError('Close WSJT-X before saving edits. Reopen it after saving to resume logging.')
    path=Path(path).resolve()
    if path.read_bytes()!=snapshot: raise RuntimeError('The log changed. Reload the log and reopen the editor before saving.')
    try: text=snapshot.decode('utf-8-sig');encoding='utf-8';bom=b'\xef\xbb\xbf' if snapshot.startswith(b'\xef\xbb\xbf') else b''
    except UnicodeDecodeError:text=snapshot.decode('latin-1');encoding='latin-1';bom=b''
    records=parse_adi(text);spans=record_spans(text)
    if not 0<=index<len(records) or len(spans)!=len(records):raise RuntimeError('Cannot locate this QSO safely.')
    record=dict(records[index])
    for key,v in fields.items():
        if v or key in record: record[key]=(v,record.get(key,('',''))[1])
    raw=' '.join('<{}:{}{}>{}'.format(k,len(v),':'+t if t else '',v) for k,(v,t) in record.items())+' <EOR>'
    start,end=spans[index];data=bom+(text[:start]+raw+text[end:]).encode(encoding)
    backup=path.with_name(path.name+'.backup-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:6])
    with backup.open('xb') as f:f.write(snapshot)
    descriptor,temp=tempfile.mkstemp(prefix='.'+path.name+'-',dir=str(path.parent))
    try:
        with os.fdopen(descriptor,'wb') as f:
            f.write(data);f.flush();os.fsync(f.fileno())
        os.chmod(temp,path.stat().st_mode & 0o777)
        if check_logger() or path.read_bytes()!=snapshot:raise RuntimeError('The log changed or WSJT-X started. Nothing was overwritten; reopen the editor.')
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)
    return backup
