"""Restore automatic uploads only after secure key retrieval and API verification."""
import json
from pathlib import Path
from PySide6.QtCore import QObject,Signal,QTimer
from drafts import atomic_write
from qrz_auto import destination_id,fingerprint
from qrz_credentials import CredentialStore


class UploadPreferences(QObject):
    notice=Signal(str)
    def __init__(self,client,automatic,settings,path,store=None,parent=None):
        super().__init__(parent)
        self.client,self.automatic,self.settings=client,automatic,settings
        self.path=Path(path);self.store=store or CredentialStore();self.state={};self.saved_digest=''
        self.restoring=False;self.awaiting_restore=False;self.error=''
        self.startup_attempted=False
        try:
            if self.path.exists():self.state=json.loads(self.path.read_text())
            if not isinstance(self.state,dict):raise ValueError('Invalid resume state.')
        except (OSError,ValueError):self.error='Automatic upload settings could not be read; automatic upload remains off.';self.state={}
        automatic.changed.connect(self.auto_changed)
        automatic.checkpoint.connect(self.checkpoint)
        client.verified_changed.connect(self.verified)
        client.verification_failed.connect(self.verification_failed)
    @property
    def remember(self):return self.settings.value('qrz/save_api_key',True,type=bool)
    def report(self,message):self.error=message;self.notice.emit(message)
    def write(self):atomic_write(self.path,json.dumps(self.state).encode())
    def remember_key(self,enabled):
        if not enabled:
            if self.settings.value('qrz/has_saved_key',False,type=bool):self.store.delete()
            self.settings.setValue('qrz/has_saved_key',False);self.saved_digest=''
            self.automatic.disable('Saved API key removed; automatic restart is disabled.')
        self.settings.setValue('qrz/save_api_key',enabled);self.settings.sync()
        if enabled and self.client.verified:self.save_verified_key()
    def save_verified_key(self):
        if not self.remember or not self.client.verified or not self.client.key:return
        digest=destination_id(self.client.key)
        if digest!=self.saved_digest or not self.settings.value('qrz/has_saved_key',False,type=bool):
            self.store.save(self.client.key);self.saved_digest=digest
            self.settings.setValue('qrz/has_saved_key',True);self.settings.sync()
        self.error='';self.notice.emit('API key saved in the system credential store.')
    def verified(self):
        try:self.save_verified_key()
        except (RuntimeError,OSError) as error:self.report(str(error));self.awaiting_restore=False;self.restoring=False;return
        if self.awaiting_restore:self.complete_restore()
    def startup(self):
        if self.startup_attempted:return
        self.startup_attempted=True
        if self.error:self.notice.emit(self.error)
        if not self.remember or not self.settings.value('qrz/has_saved_key',False,type=bool):return
        try:key=self.store.load()
        except RuntimeError as error:self.report(str(error));return
        if not key:self.report('No saved QRZ API key was found. Enter it once in QRZ upload settings.');return
        self.restoring=True
        self.client.configure(key);self.saved_digest=destination_id(key)
        self.awaiting_restore=bool(self.state.get('enabled'))
        if self.awaiting_restore:
            self.notice.emit('Restoring automatic upload: checking QRZ access…');self.client.check_key()
        else:
            self.restoring=False;self.notice.emit('QRZ API key restored from the system credential store.')
    def verification_failed(self,message):
        if self.awaiting_restore:
            self.restoring=False
            self.report('Automatic upload is waiting for QRZ verification. Check the API key to resume. '+message)
    def complete_restore(self):
        try:
            source,original,corrected,conflicts=self.automatic.provider()
            if source!=self.state.get('source'):raise ValueError('The monitored log differs from the saved automatic-upload log.')
            if destination_id(self.client.key)!=self.state.get('destination'):raise ValueError('The QRZ destination key changed.')
            prefix=self.state.get('prefix',[])
            if len(original)<len(prefix) or [fingerprint(r) for r in original[:len(prefix)]]!=prefix:
                raise ValueError('Existing source QSOs changed or the log was truncated.')
            if conflicts:raise ValueError('Resolve the temporary-edit conflicts first.')
            for record in corrected[len(prefix):]:
                receipt=self.automatic.ledger.receipt(record,destination_id(self.client.key),self.state['station'])
                if receipt.get('status') in ('Sending','Unknown','Rejected'):
                    raise ValueError('A previous upload needs review. Check QRZ before enabling automatic upload again.')
            self.automatic.enable(self.state['station'])
            self.automatic.baseline=original[:len(prefix)]
            self.restoring=False;self.awaiting_restore=False;self.checkpoint()
            self.error='';self.notice.emit('Automatic QRZ upload restored. New unsent QSOs will be sent.')
        except (KeyError,ValueError,TypeError) as error:
            self.restoring=False;self.awaiting_restore=False
            self.automatic.disable('Automatic upload paused: '+str(error))
    def auto_changed(self,enabled):
        if self.restoring:return
        self.awaiting_restore=False
        try:
            if enabled:
                self.save_verified_key()
                if not self.remember or not self.settings.value('qrz/has_saved_key',False,type=bool):
                    # Session-only operation is still allowed if secure remembering was explicitly disabled.
                    self.state={'enabled':False};self.write();return
                self.checkpoint()
            else:
                self.state['enabled']=False;self.write()
        except (OSError,RuntimeError) as error:
            self.report(str(error))
            if enabled:self.automatic.disable('Automatic upload paused: secure settings could not be saved.')
    def checkpoint(self):
        if self.restoring or not self.automatic.enabled or not self.remember:return
        if not self.settings.value('qrz/has_saved_key',False,type=bool):return
        self.state={'enabled':True,'source':self.automatic.source,'station':self.automatic.station,
                    'destination':destination_id(self.client.key),'prefix':[fingerprint(r) for r in self.automatic.baseline]}
        try:self.write()
        except OSError as error:
            self.report('Automatic upload checkpoint could not be saved.')
            self.automatic.disable('Automatic upload paused: checkpoint could not be saved.')
    def prepare_shutdown(self):
        self.automatic.suspending=True;self.automatic.timer.stop()
    def cancel_shutdown(self):
        if self.automatic.enabled:
            # Unsent rows in a stopped batch are scanned again; completed receipts are skipped.
            length=len(self.state.get('prefix',[]));self.automatic.baseline=self.automatic.baseline[:length]
            self.automatic.suspending=False;self.automatic.timer.start()
    def shutdown(self):
        # The last completed-batch checkpoint remains authoritative, including when a batch was stopped.
        self.prepare_shutdown();self.settings.sync()
