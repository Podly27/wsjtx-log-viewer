"""Persistent per-destination upload receipts and opt-in append-only automation."""
import hashlib
import json
from copy import deepcopy
from datetime import datetime,timezone
from pathlib import Path
from PySide6.QtCore import QObject,Signal,QTimer
from core import value
from drafts import atomic_write
from qrz_upload import prepare_records


def destination_id(key):
    return hashlib.sha256(key.encode()).hexdigest()


def fingerprint(record,station=''):
    fields={k:v[0] for k,v in record.items() if v[0]}
    if not fields.get('STATION_CALLSIGN'):fields['STATION_CALLSIGN']=station.upper()
    for key in ('CALL','STATION_CALLSIGN','MODE','SUBMODE','BAND'):
        if key in fields:fields[key]=fields[key].upper()
    return hashlib.sha256(json.dumps(fields,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


class UploadLedger(QObject):
    changed=Signal()
    def __init__(self,path,parent=None):
        super().__init__(parent);self.path=Path(path);self.active='';self.books={};self.error=''
        try:
            if self.path.exists():
                data=json.loads(self.path.read_text());self.active=data['active'];self.books=data['books']
                if not isinstance(self.books,dict):raise ValueError('Invalid upload history.')
                interrupted=False
                for book in self.books.values():
                    for receipt in book.get('receipts',{}).values():
                        if receipt.get('status')=='Sending':
                            receipt['status']='Unknown';receipt['detail']='The previous request was interrupted. Check QRZ before retrying.';interrupted=True
                if interrupted:self.save()
        except (OSError,ValueError,KeyError,TypeError):
            self.error='Upload history could not be read. Automatic upload is unavailable until this is resolved.'
    def save(self):
        atomic_write(self.path,json.dumps({'active':self.active,'books':self.books}).encode())
    def select(self,key):
        self.active=destination_id(key);self.books.setdefault(self.active,{'station':'','receipts':{}})
        self.changed.emit()
    def receipt(self,record,destination=None,station=''):
        book=self.books.get(destination or self.active,{})
        return book.get('receipts',{}).get(fingerprint(record,station or book.get('station','')), {})
    def mark(self,key,row,station):
        destination=destination_id(key);self.active=destination
        book=self.books.setdefault(destination,{'station':station,'receipts':{}});book['station']=station
        receipt={'status':row['status'],'detail':row['detail'],'utc':datetime.now(timezone.utc).isoformat()}
        book['receipts'][fingerprint(row['record'],station)]=receipt
        try:self.save()
        except OSError:
            self.error='QRZ replied, but upload history could not be saved. Results are available only in this session.'
            raise
        finally:self.changed.emit()


class AutoUpload(QObject):
    checkpoint=Signal()
    changed=Signal(bool)
    message=Signal(str)
    def __init__(self,client,ledger,provider,parent=None):
        super().__init__(parent);self.client=client;self.ledger=ledger;self.provider=provider
        self.enabled=False;self.station='';self.source='';self.baseline=[];self.pause_reason='';self.suspending=False
        self.timer=QTimer(self);self.timer.setInterval(1000);self.timer.timeout.connect(self.tick)
        client.row_finished.connect(self.record_result)
        client.finished.connect(self.batch_finished)
        client.credentials_changed.connect(lambda:self.disable('API key changed. Enable automatic upload again after verification.'))
        client.stop_requested.connect(lambda:None if self.suspending else self.disable('Automatic upload stopped.'))
        client.before_send=self.record_start
    def enable(self,station,include_existing=False):
        if self.client.busy:raise ValueError('Wait for the current QRZ operation to finish.')
        if not self.client.verified:raise ValueError('Check the API key first.')
        if self.ledger.error:raise ValueError(self.ledger.error)
        source,original,corrected,conflicts=self.provider()
        if not source:raise ValueError('Choose a live WSJT-X log first.')
        if conflicts:raise ValueError('Resolve temporary-edit conflicts before enabling automatic upload.')
        # Validate station independently of whether the current log has any QSOs.
        import re
        station=station.strip().upper()
        if not re.fullmatch(r'[A-Z0-9/]+',station):raise ValueError('Enter your station callsign.')
        if self.client.book_station and self.client.book_station!=station:raise ValueError('Station does not match the verified QRZ logbook.')
        self.station=station;self.source=source;self.baseline=[] if include_existing else deepcopy(original)
        self.enabled=True;self.suspending=False;self.pause_reason='';self.timer.start();self.changed.emit(True)
    def disable(self,reason='Automatic upload is off.'):
        self.enabled=False;self.timer.stop();self.pause_reason=reason;self.changed.emit(False);self.message.emit(reason)
    def tick(self):
        if not self.enabled or self.client.busy:return
        if not self.client.verified:self.disable('Automatic upload paused: verify the QRZ API key.');return
        source,original,corrected,conflicts=self.provider()
        if source!=self.source:self.disable('Automatic upload paused: the monitored log changed.');return
        if conflicts:self.disable('Automatic upload paused: temporary-edit conflicts.');return
        if len(original)<len(self.baseline) or original[:len(self.baseline)]!=self.baseline:
            self.disable('Automatic upload paused: existing log records changed or the log was truncated.');return
        new=corrected[len(self.baseline):];self.baseline=deepcopy(original)
        pending=[]
        try:
            for record in new:
                # Failed/unknown attempts require an explicit manual review rather than blind retries.
                if self.ledger.receipt(record,destination_id(self.client.key),self.station):continue
                pending.extend(prepare_records([record],self.station))
            if pending:self.client.start(pending,self.station)
            else:self.checkpoint.emit()
        except ValueError as error:self.disable('Automatic upload paused: '+str(error))
    def record_start(self,row):
        receipt=dict(row,status='Sending',detail='QRZ request pending. If interrupted, check QRZ before retrying.')
        self.ledger.mark(getattr(self.client,'batch_key',self.client.key),receipt,value(row['record'],'STATION_CALLSIGN'))
    def record_result(self,row):
        if row['status'] not in ('Uploaded','Duplicate','Rejected','Unknown'):return
        station=value(row['record'],'STATION_CALLSIGN')
        try:self.ledger.mark(getattr(self.client,'batch_key',self.client.key),row,station)
        except OSError:self.disable(self.ledger.error)
    def batch_finished(self):
        if self.suspending:return
        if self.enabled and (not self.client.verified or any(row['status'] in ('Unknown','Rejected','Not sent') for row in self.client.results)):
            self.disable('Automatic upload paused. Review the QRZ results before enabling it again.')
        elif self.enabled:self.checkpoint.emit()
