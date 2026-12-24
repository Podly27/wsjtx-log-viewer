"""Queue profile refreshes after confirmed Logbook uploads, independently of uploads."""
import json
import re
from PySide6.QtCore import QObject, QTimer, Signal
from core import value


class UploadEnrichment(QObject):
    notice = Signal(str)

    def __init__(self, client, uploader, settings, parent=None):
        super().__init__(parent)
        self.client, self.settings = client, settings
        self.active = ''; self.paused = False; self.message = ''
        try:
            saved = json.loads(settings.value('qrz/pending_profile_refresh', '[]'))
            if not isinstance(saved, list): raise ValueError('Invalid queue')
            self.pending = list(dict.fromkeys(c for c in saved if isinstance(c, str) and re.fullmatch(r'[A-Z0-9/]+',c)))
        except (ValueError, TypeError):
            self.pending = []
        uploader.row_finished.connect(self.uploaded)
        client.profile_received.connect(self.received)
        client.busy_changed.connect(self.busy_changed)
        client.credentials_changed.connect(self.resume)
        client.stopped.connect(self.pause)
        client.preferences_changed.connect(self.preference_changed)
        QTimer.singleShot(0, self.kick)

    @property
    def enabled(self):
        return self.settings.value('qrz/refresh_after_upload', True, type=bool)

    def report(self, text):
        self.message = text; self.notice.emit(text)

    def save(self):
        self.settings.setValue('qrz/pending_profile_refresh', json.dumps(self.pending))
        self.settings.sync()

    def uploaded(self, row):
        if row.get('status') not in ('Uploaded', 'Duplicate') or not self.enabled:
            return
        call = value(row.get('record', {}), 'CALL').strip().upper()
        if not call: return
        if call not in self.pending:
            self.pending.append(call); self.save()
        self.resume()

    def preference_changed(self):
        if self.enabled: self.resume()

    def resume(self):
        self.paused = False
        QTimer.singleShot(0, self.kick)

    def pause(self):
        self.paused = True

    def kick(self):
        if self.paused or self.client.busy or self.active or not self.pending or not self.enabled:
            return
        if not self.client.username or not self.client.password:
            self.report(f'{len(self.pending)} QRZ profile refreshes pending. Enter the XML username and password in QRZ.com…; the Logbook API key cannot fetch names or locators.')
            return
        self.active = self.pending[0]
        self.report('Refreshing QRZ name and locator for ' + self.active + '…')
        self.client.start([self.active], refresh=True)

    def received(self, call):
        if call in self.pending:
            self.pending.remove(call); self.save()
            self.report('QRZ station details updated. ' + (f'{len(self.pending)} remaining.' if self.pending else ''))

    def busy_changed(self, busy):
        if busy: return
        if self.active:
            call = self.active; self.active = ''
            if call in self.pending:
                self.paused = True
                self.report('QSO upload was kept. QRZ profile refresh for ' + call + ' did not complete. Check XML access or download station details manually; pending refreshes are retained.')
                return
            self.report('QRZ station details updated. ' + (f'{len(self.pending)} remaining.' if self.pending else ''))
        QTimer.singleShot(1000, self.kick)
