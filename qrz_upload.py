"""Explicit, paced QRZ Logbook INSERTs. Keys and request bodies are memory-only."""
import re
from datetime import datetime
from urllib.parse import parse_qs, urlencode
from PySide6.QtCore import QObject, Signal, QTimer, QUrl, QByteArray, Qt
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QLineEdit,QLabel,QPushButton,
    QHBoxLayout,QComboBox,QCheckBox,QDialogButtonBox,QMessageBox,QTableWidget,QTableWidgetItem,QHeaderView)
from core import value

ENDPOINT='https://logbook.qrz.com/api'


def parse_response(raw):
    if len(raw)>1024*1024:raise ValueError('QRZ returned an oversized response.')
    pairs=parse_qs(raw.decode('utf-8-sig'),keep_blank_values=True,strict_parsing=False)
    result={k.upper():v[-1] for k,v in pairs.items()}
    if not result.get('RESULT'):raise ValueError('QRZ returned an unrecognized response.')
    return result


def prepare_records(records,station):
    station=station.strip().upper()
    if not re.fullmatch(r'[A-Z0-9/]+',station):raise ValueError('Enter your station callsign, matching the QRZ logbook.')
    if not records:raise ValueError('No QSOs in this selection.')
    result=[]
    for number,original in enumerate(records,1):
        record=dict(original)
        for field in ('CALL','QSO_DATE','TIME_ON','BAND','MODE'):
            if not value(record,field).strip():raise ValueError(f'QSO {number}: {field} is required.')
        if not re.fullmatch(r'[A-Za-z0-9/]+',value(record,'CALL')):raise ValueError(f'QSO {number}: invalid callsign.')
        date,time=value(record,'QSO_DATE'),value(record,'TIME_ON')
        if not re.fullmatch(r'\d{8}',date) or not re.fullmatch(r'\d{4}(\d{2})?',time):raise ValueError(f'QSO {number}: invalid UTC date or time.')
        try:datetime.strptime(date+time,'%Y%m%d%H%M%S' if len(time)==6 else '%Y%m%d%H%M')
        except ValueError:raise ValueError(f'QSO {number}: invalid UTC date or time.')
        source_station=value(record,'STATION_CALLSIGN').strip().upper()
        if source_station and source_station!=station:raise ValueError(f'QSO {number}: STATION_CALLSIGN is {source_station}, but the upload station is {station}. Select QSOs for one station only.')
        record['STATION_CALLSIGN']=(station,record.get('STATION_CALLSIGN',('',''))[1])
        adif=' '.join('<{}:{}{}>{}'.format(k,len(v),':'+kind if kind else '',v) for k,(v,kind) in record.items())+' <EOR>'
        result.append({'record':record,'adif':adif,'status':'Pending','detail':''})
    return result


class QrzUploader(QObject):
    changed=Signal()
    row_finished=Signal(object)
    finished=Signal()
    credentials_changed=Signal()
    stop_requested=Signal()
    verified_changed=Signal()
    verification_failed=Signal(str)
    message=Signal(str)
    busy_changed=Signal(bool)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.network=QNetworkAccessManager(self)
        self.before_send=None
        self.key='';self.verified=False;self.book_station='';self.book_label=''
        self.busy=False;self.reply=None;self.results=[];self.index=0;self.stopping=False
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.send_next)
    def configure(self,key):
        key=key.strip()
        if key!=self.key:
            self.key=key;self.verified=False;self.book_station='';self.book_label='';self.credentials_changed.emit()
    def clean(self,message):
        return (message.replace(self.key,'[hidden]') if self.key else message)[:500]
    def post(self,parameters,callback,failed):
        request=QNetworkRequest(QUrl(ENDPOINT))
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader,'application/x-www-form-urlencoded')
        request.setRawHeader(b'User-Agent',b'WSJTX-Log-Viewer/0.4.0 (+https://github.com/Podly27/wsjtx-log-viewer)')
        request.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute,False)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setTransferTimeout(30000)
        reply=self.network.post(request,QByteArray(urlencode(parameters).encode('ascii')));self.reply=reply
        def finished():
            self.reply=None
            try:
                code=reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
                if reply.error()!=QNetworkReply.NetworkError.NoError or code!=200:raise ValueError('QRZ network/HTTP request failed.')
                callback(parse_response(bytes(reply.readAll())))
            except (ValueError,UnicodeError) as error:failed(str(error))
            finally:reply.deleteLater()
        reply.finished.connect(finished)
    def set_busy(self,busy):self.busy=busy;self.busy_changed.emit(busy)
    def check_key(self):
        if self.busy:return
        self.verified=False
        if not self.key:self.message.emit('Enter the API Key from your QRZ Logbook settings.');return
        self.set_busy(True);self.message.emit('Checking QRZ Logbook API access…')
        self.post({'KEY':self.key,'ACTION':'STATUS'},self.checked,self.check_failed)
    def checked(self,response):
        self.set_busy(False)
        if response['RESULT']!='OK':
            reason=self.clean(response.get('REASON') or 'QRZ API key or subscription was not accepted.')
            self.message.emit(reason);self.verification_failed.emit(reason);return
        data={k.upper():v[-1] for k,v in parse_qs(response.get('DATA',''),keep_blank_values=True).items()}
        data.update({k:v for k,v in response.items() if k!='DATA'})
        self.book_station=(data.get('STATION_CALLSIGN') or data.get('CALLSIGN') or data.get('CALL') or '').strip().upper()
        self.book_label=data.get('BOOKNAME') or data.get('BOOK_NAME') or self.book_station
        self.verified=True;self.verified_changed.emit()
        self.message.emit('API key verified'+(' · '+self.clean(self.book_label) if self.book_label else '. Confirm the destination logbook for this key on QRZ.'))
    def check_failed(self,message):self.set_busy(False);self.message.emit(message+' API key was not verified.');self.verification_failed.emit(message)
    def start(self,prepared,station):
        if self.busy:raise ValueError('Another QRZ request is in progress.')
        if not self.verified:raise ValueError('Check the API key before uploading.')
        if self.book_station and self.book_station!=station.upper():raise ValueError('The verified QRZ logbook callsign does not match your station callsign.')
        if not prepared:raise ValueError('No QSOs to upload.')
        self.results=[dict(row,record=dict(row['record']),status='Pending',detail='') for row in prepared]
        self.batch_key=self.key;self.index=0;self.stopping=False;self.set_busy(True);self.changed.emit();self.send_next()
    def send_next(self):
        if not self.busy:return
        if self.stopping or self.index>=len(self.results):self.finish();return
        row=self.results[self.index];row['status']='Sending';self.changed.emit()
        self.message.emit(f'Sending QSO {self.index+1}/{len(self.results)} to QRZ…')
        if self.before_send:
            try:self.before_send(row)
            except OSError:
                row['status']='Not sent';row['detail']='Upload history could not be saved; no request was sent.'
                self.stopping=True;self.finish();return
        # Never pass OPTION=REPLACE. Duplicate or confirmed QSOs must stay untouched.
        self.post({'KEY':self.key,'ACTION':'INSERT','ADIF':row['adif']},self.received,self.uncertain)
    def received(self,response):
        row=self.results[self.index];result=response['RESULT'];reason=self.clean(response.get('REASON',''))
        if result=='OK' and response.get('COUNT')=='1':
            row['status']='Uploaded';row['detail']='QRZ log ID: '+response.get('LOGID',response.get('LOGIDS',''))
        elif result=='FAIL' and 'duplicate' in reason.lower():
            row['status']='Duplicate';row['detail']=reason or 'Already present on QRZ; not overwritten.'
        elif result in ('FAIL','AUTH'):
            row['status']='Rejected';row['detail']=reason or 'QRZ rejected this QSO.'
        else:
            self.uncertain('QRZ did not clearly confirm this insertion.');return
        self.row_finished.emit(dict(row));self.index+=1;self.changed.emit()
        if result=='AUTH' or (result=='FAIL' and any(text in reason.lower() for text in ('invalid key','access key','subscription','permission denied'))):self.verified=False;self.stopping=True
        if self.stopping or self.index>=len(self.results):self.finish()
        else:self.timer.start(1000)
    def uncertain(self,message):
        row=self.results[self.index];row['status']='Unknown';row['detail']=message+' Check QRZ before retrying; the QSO may have been accepted.'
        self.row_finished.emit(dict(row));self.index+=1;self.stopping=True;self.changed.emit();self.finish()
    def stop_after_current(self):
        if not self.busy:return
        self.stop_requested.emit();self.stopping=True;self.timer.stop()
        if self.reply:self.message.emit('Stopping after the current request. It cannot be recalled once sent.')
        else:self.finish()
    def finish(self):
        self.timer.stop()
        for row in self.results:
            if row['status']=='Pending':row['status']='Not sent'
        self.set_busy(False);self.changed.emit()
        counts={status:sum(r['status']==status for r in self.results) for status in ('Uploaded','Duplicate','Rejected','Unknown','Not sent')}
        self.finished.emit()
        self.message.emit(' · '.join(f'{number} {status.lower()}' for status,number in counts.items() if number) or 'No QSOs sent.')


class QrzUploadDialog(QDialog):
    def __init__(self,parent,client,settings,rows,automatic=None,preferences=None):
        super().__init__(parent);self.client=client;self.settings=settings;self.rows=rows;self.automatic=automatic;self.preferences=preferences
        self.setWindowTitle('Upload QSOs to QRZ Logbook');self.resize(800,540)
        layout=QVBoxLayout(self);form=QFormLayout()
        self.api_key=QLineEdit(client.key);self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.station=QLineEdit(settings.value('qrz/upload_station',''))
        if not self.station.text():
            try:
                stations={value(r,'STATION_CALLSIGN').strip().upper() for r in rows(False) if value(r,'STATION_CALLSIGN').strip()}
                if len(stations)==1:self.station.setText(next(iter(stations)))
            except ValueError:pass
        self.scope=QComboBox();self.scope.addItems(['Selected QSOs','Filtered QSOs'])
        form.addRow('Logbook API Key',self.api_key);form.addRow('Your station callsign',self.station);form.addRow('Send',self.scope);layout.addLayout(form)
        hint=QLabel('Get the API Key from the destination QRZ Logbook settings. This is separate from the XML lookup password. QRZ API upload requires a subscription. Use the system credential store to remember the key securely. Temporary corrections are included.');hint.setWordWrap(True);layout.addWidget(hint)
        self.remember_key=QCheckBox('Save API key securely in the system credential store')
        self.remember_key.setChecked(preferences.remember if preferences else False)
        self.remember_key.setEnabled(preferences is not None);layout.addWidget(self.remember_key)
        self.key_notice=QLabel(preferences.error if preferences else 'API key is kept only in memory.')
        self.key_notice.setTextFormat(Qt.TextFormat.PlainText);self.key_notice.setWordWrap(True);layout.addWidget(self.key_notice)
        if preferences:
            preferences.notice.connect(self.key_notice.setText);self.remember_key.toggled.connect(self.remember_changed)
        self.auto_toggle=QCheckBox('Automatically upload new QSOs')
        self.include_existing=QCheckBox('Also upload existing unsent QSOs when enabling')
        layout.addWidget(self.auto_toggle);layout.addWidget(self.include_existing)
        if automatic:
            self.auto_toggle.setChecked(automatic.enabled)
            self.auto_toggle.toggled.connect(self.toggle_automatic)
            automatic.changed.connect(self.sync_auto)
        else:self.auto_toggle.setEnabled(False);self.include_existing.setEnabled(False)
        self.selection=QLabel();layout.addWidget(self.selection)
        controls=QHBoxLayout();self.check=QPushButton('Check API key');self.upload=QPushButton('Review and upload…');self.stop=QPushButton('Stop after current')
        for button in (self.check,self.upload,self.stop):controls.addWidget(button)
        layout.addLayout(controls)
        self.report=QTableWidget(0,6);self.report.setHorizontalHeaderLabels(['Callsign','Date UTC','Time UTC','Band','Result','Details'])
        self.report.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);self.report.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents);self.report.horizontalHeader().setStretchLastSection(True);layout.addWidget(self.report,1)
        self.status=QLabel('Check the API key, then review the selected QSOs before sending.');self.status.setTextFormat(Qt.TextFormat.PlainText);self.status.setWordWrap(True);layout.addWidget(self.status)
        if automatic:automatic.message.connect(self.status.setText)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);buttons.rejected.connect(self.accept);layout.addWidget(buttons)
        self.check.clicked.connect(self.check_key);self.upload.clicked.connect(self.review);self.stop.clicked.connect(client.stop_after_current)
        self.scope.currentIndexChanged.connect(self.update_selection)
        self.api_key.textEdited.connect(lambda _:client.configure(self.api_key.text()))
        client.message.connect(self.status.setText);client.changed.connect(self.render_report);client.busy_changed.connect(self.set_busy)
        self.update_selection();self.render_report();self.set_busy(client.busy)
    def update_selection(self):
        try:count=len(self.rows(self.scope.currentIndex()==0));self.selection.setText(f'{count} QSOs in this scope.')
        except ValueError as error:self.selection.setText(str(error))
    def remember_changed(self,enabled):
        if not self.preferences:return
        try:self.preferences.remember_key(enabled)
        except (RuntimeError,OSError) as error:
            self.remember_key.blockSignals(True);self.remember_key.setChecked(self.preferences.remember);self.remember_key.blockSignals(False)
            self.key_notice.setText(str(error))
    def check_key(self):
        self.client.configure(self.api_key.text());self.client.check_key()
    def review(self):
        self.client.configure(self.api_key.text())
        try:
            if not self.client.verified:raise ValueError('Click Check API key before uploading.')
            station=self.station.text().strip().upper()
            prepared=prepare_records(self.rows(self.scope.currentIndex()==0),station)
            if self.client.book_station and self.client.book_station!=station:raise ValueError('Station callsign does not match the verified QRZ logbook.')
        except ValueError as error:QMessageBox.warning(self,'Upload not started',str(error));return
        dates=sorted(value(row['record'],'QSO_DATE') for row in prepared)
        text=(f'Send {len(prepared)} QSOs for {station} to the QRZ Logbook selected by this API key?\n'
              f'UTC dates: {dates[0]} – {dates[-1]}\n\n'
              'All fields in these QSOs, including temporary corrections, will be sent to QRZ.com. Existing duplicates will not be overwritten.')
        answer=QMessageBox.question(self,'Confirm QRZ upload',text,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:return
        self.settings.setValue('qrz/upload_station',station)
        try:self.client.start(prepared,station)
        except ValueError as error:QMessageBox.warning(self,'Upload not started',str(error))
    def render_report(self):
        self.report.setRowCount(len(self.client.results))
        for i,row in enumerate(self.client.results):
            values=[value(row['record'],k) for k in ('CALL','QSO_DATE','TIME_ON','BAND')]+[row['status'],row['detail']]
            for j,text in enumerate(values):self.report.setItem(i,j,QTableWidgetItem(text))
    def toggle_automatic(self,enabled):
        if not self.automatic:return
        if not enabled:
            self.automatic.disable();self.client.stop_after_current();self.set_busy(self.client.busy);return
        self.client.configure(self.api_key.text())
        station=self.station.text().strip().upper()
        try:
            if not self.client.verified:raise ValueError('Check the API key first.')
            if self.client.busy:raise ValueError('Wait for the current operation to finish.')
            text=(f'Enable automatic upload to QRZ.com for {station}?\n\n'
                'New QSOs appended to the current log will be sent with all fields and temporary corrections, regardless of table filters. '
                + ('Existing unsent QSOs will also be included. ' if self.include_existing.isChecked() else 'Existing QSOs will not be sent. ')
                + ('The API key and automatic-upload setting will be restored after restart using the system credential store. ' if self.preferences and self.preferences.remember else 'Automatic upload will run only in this session. ')
                + 'Duplicates are not overwritten.')
            if QMessageBox.question(self,'Enable automatic QRZ upload?',text,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
                self.sync_auto(False);return
            self.automatic.enable(station,self.include_existing.isChecked())
            self.settings.setValue('qrz/upload_station',station)
        except ValueError as error:
            self.sync_auto(False);QMessageBox.warning(self,'Automatic upload not enabled',str(error))
        self.set_busy(self.client.busy)
    def sync_auto(self,enabled):
        self.auto_toggle.blockSignals(True);self.auto_toggle.setChecked(enabled);self.auto_toggle.blockSignals(False)
        self.set_busy(self.client.busy)
    def set_busy(self,busy):
        for widget in (self.check,self.upload,self.api_key,self.station,self.scope):widget.setEnabled(not busy)
        self.stop.setEnabled(busy and bool(self.client.results))
        enabled=bool(self.automatic and self.automatic.enabled)
        for widget in (self.api_key,self.station,self.check):widget.setEnabled(not busy and not enabled)
        self.include_existing.setEnabled(not busy and not enabled)
        self.remember_key.setEnabled(self.preferences is not None and not busy and not enabled)
        self.auto_toggle.setEnabled(self.automatic is not None and (enabled or not busy))
        self.auto_toggle.setText('Automatically upload new QSOs — ' + ('ON' if enabled else 'OFF'))
    def done(self,result):
        if self.client.busy and not (self.automatic and self.automatic.enabled):
            self.client.stop_after_current();self.status.setText('Wait for the current request to finish, then close this window.');return
        self.client.configure(self.api_key.text());super().done(result)
