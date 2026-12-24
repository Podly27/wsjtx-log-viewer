"""QRZ XML lookup over HTTPS. The profile cache contains no credentials or session keys."""
import json
import math
import re
from urllib.parse import urlencode
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from PySide6.QtCore import QObject, Signal, QTimer, Qt, QUrl, QUrlQuery, QByteArray
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QLineEdit,QLabel,QPushButton,
    QHBoxLayout,QComboBox,QCheckBox,QDialogButtonBox,QMessageBox)
from drafts import atomic_write
from qrz_data import profile_from_response, PROFILE_SCHEMA

ENDPOINT='https://xmldata.qrz.com/xml/current/'


def parse_response(data):
    if len(data)>1024*1024: raise ValueError('QRZ response is too large.')
    root=ET.fromstring(data)
    if root.tag.split('}')[-1]!='QRZDatabase':raise ValueError('Unexpected QRZ response.')
    result={}
    for node in root:
        result[node.tag.split('}')[-1]]={child.tag.split('}')[-1]:(child.text or '').strip() for child in node}
    return result


def position_from_response(data, requested):
    station=data.get('Callsign',{})
    if station.get('call','').upper()!=requested.upper():return None
    if station.get('geoloc','').lower()=='dxcc':return None
    try:lat,lon=float(station['lat']),float(station['lon'])
    except (ValueError,KeyError):return None
    if not (math.isfinite(lat) and math.isfinite(lon) and -90<=lat<=90 and -180<=lon<=180):return None
    return {'lat':lat,'lon':lon,'source':station.get('geoloc','QRZ profile'),
            'updated':datetime.now(timezone.utc).isoformat()}


class QrzClient(QObject):
    changed=Signal()
    profile_received=Signal(str)
    credentials_changed=Signal()
    preferences_changed=Signal()
    stopped=Signal()
    status=Signal(str)
    busy_changed=Signal(bool)
    def __init__(self,path,parent=None):
        super().__init__(parent)
        self.path=Path(path);self.positions={};self.username='';self.password='';self.key=''
        self.queue=[];self.reply=None;self.busy=False;self.total=0;self.done=0;self.found=0
        self.current='';self.relogged=False;self.generation=0
        self.network=QNetworkAccessManager(self)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.next_call)
        self.cache_error=''
        try:
            if self.path.exists():
                loaded=json.loads(self.path.read_text())
                for call,position in loaded.items():
                    if not re.fullmatch(r'[A-Z0-9/]+',call):continue
                    if not isinstance(position,dict):continue
                    normalized=profile_from_response({'Callsign':dict(position,call=call,geoloc=position.get('source','QRZ profile'),name_fmt=position.get('name',''))},call)
                    if normalized:
                        normalized['schema']=position.get('schema',1);normalized['updated']=position.get('updated','')
                        self.positions[call]=normalized
        except (OSError,ValueError,TypeError,AttributeError):self.cache_error='QRZ station cache could not be read.'
    def credentials(self,username,password):
        changed=(username,password)!=(self.username,self.password)
        if changed:self.key=''
        self.username,self.password=username,password
        if changed:self.credentials_changed.emit()
    def start(self,calls,refresh=False):
        if self.busy:return
        if not self.username or not self.password:
            self.status.emit('Enter your QRZ username and password.');return
        self.queue=list(dict.fromkeys(c.upper().strip() for c in calls if re.fullmatch(r'[A-Za-z0-9/]+',c.strip())))
        if not refresh:self.queue=[c for c in self.queue if self.positions.get(c,{}).get('schema')!=PROFILE_SCHEMA]
        self.total=len(self.queue);self.done=self.found=0;self.current='';self.relogged=False
        self.generation+=1;self.busy=True;self.busy_changed.emit(True)
        if self.key:self.next_call()
        else:self.login()
    def test_login(self):
        self.key='';self.start([],True)
    def post(self,parameters,callback):
        request=QNetworkRequest(QUrl(ENDPOINT));request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader,'application/x-www-form-urlencoded')
        request.setRawHeader(b'User-Agent',b'WSJTX-Log-Viewer/0.3.0 (+https://github.com/Podly27/wsjtx-log-viewer)')
        request.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute,False)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setTransferTimeout(20000)
        token=self.generation
        reply=self.network.post(request,QByteArray(urlencode(parameters).encode('ascii')))
        self.reply=reply
        def finished():
            if token!=self.generation:reply.deleteLater();return
            self.reply=None
            try:
                if reply.error()!=QNetworkReply.NetworkError.NoError:raise ValueError('QRZ network request failed. Check your internet connection and try again.')
                callback(parse_response(bytes(reply.readAll())))
            except (ValueError,ET.ParseError) as e:self.finish(str(e))
            finally:reply.deleteLater()
        reply.finished.connect(finished)
    def clean(self,message):
        for secret in (self.password,self.key):
            if secret:message=message.replace(secret,'[hidden]')
        return message[:500]
    def login(self):
        self.status.emit('Connecting to QRZ.com…')
        self.post({'username':self.username,'password':self.password,'agent':'WSJTXLogViewer-0.3'},self.logged_in)
    def logged_in(self,data):
        session=data.get('Session',{});key=session.get('Key','')
        if session.get('Error') or not key:
            self.finish(self.clean(session.get('Error') or 'QRZ login failed.'));return
        self.key=key
        message=session.get('Message','')
        if session.get('SubExp','').lower()=='non-subscriber':
            self.finish('Signed in, but this account has no XML subscription. Full coordinates require QRZ XML access.');return
        self.status.emit(self.clean(message or 'QRZ login successful.'))
        if self.current:self.lookup()
        elif self.queue:self.timer.start(1000)
        else:self.finish(self.clean(message or 'QRZ login successful.'))
    def next_call(self):
        if not self.busy:return
        if not self.queue:
            self.finish(f'QRZ complete: {self.found} station profiles downloaded, {self.done-self.found} unavailable.');return
        self.current=self.queue.pop(0);self.relogged=False;self.lookup()
    def lookup(self):
        self.status.emit(f'QRZ {self.done+1}/{self.total} · {self.current}')
        self.post({'s':self.key,'callsign':self.current},self.received)
    def received(self,data):
        session=data.get('Session',{})
        if not session.get('Key'):
            if not self.relogged:self.relogged=True;self.key='';self.login();return
            self.finish(self.clean(session.get('Error') or 'QRZ session expired. Sign in again.'));return
        self.key=session['Key']
        position=profile_from_response(data,self.current)
        if position:position['updated']=datetime.now(timezone.utc).isoformat()
        if position:
            self.positions[self.current]=position
            try:atomic_write(self.path,json.dumps(self.positions).encode())
            except OSError:
                self.finish('Station details received, but the QRZ cache could not be saved.');self.changed.emit();return
            self.found+=1;self.profile_received.emit(self.current);self.changed.emit()
        self.done+=1;self.current=''
        notice=session.get('Error') or session.get('Message')
        if notice:self.status.emit(self.clean(notice))
        self.timer.start(1000)
    def finish(self,message):
        self.timer.stop();self.busy=False;self.queue=[];self.current=''
        self.busy_changed.emit(False);self.status.emit(message)
    def cancel(self):
        self.stopped.emit()
        self.generation+=1;self.timer.stop()
        if self.reply:self.reply.abort();self.reply=None
        self.finish('QRZ download stopped. Downloaded station details were kept.')


class QrzDialog(QDialog):
    def __init__(self,parent,client,settings,calls,enrichment=None,preferences=None):
        super().__init__(parent);self.client=client;self.settings=settings;self.calls=calls;self.preferences=preferences
        self.setWindowTitle('QRZ.com · configuration and station details');self.resize(600,460)
        layout=QVBoxLayout(self);form=QFormLayout()
        self.username=QLineEdit(client.username or settings.value('qrz/username',''))
        self.password=QLineEdit(client.password);self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow('QRZ username',self.username);form.addRow('Password',self.password)
        self.scope=QComboBox();self.scope.addItems(['Filtered stations','Selected stations'])
        form.addRow('Download details for',self.scope);layout.addLayout(form)
        self.remember_login=QCheckBox('Save XML login securely in the system credential store')
        self.remember_login.setChecked(preferences.remember if preferences else False)
        self.remember_login.setEnabled(preferences is not None);layout.addWidget(self.remember_login)
        self.remember_login.toggled.connect(self.remember_changed)
        self.enabled=QCheckBox('Use QRZ names and locators in the viewer');self.enabled.setChecked(settings.value('qrz/enabled',True,type=bool));layout.addWidget(self.enabled)
        self.after_upload=QCheckBox('Refresh names and locators automatically after QSO upload')
        self.after_upload.setChecked(settings.value('qrz/refresh_after_upload',True,type=bool));layout.addWidget(self.after_upload)
        self.after_upload.toggled.connect(self.save_preferences)
        self.refresh=QCheckBox('Refresh station details already downloaded');layout.addWidget(self.refresh)
        note=QLabel('Download station names and 6/8-character locators for the table and map. Missing QSO locators use QRZ data; a different QSO locator takes priority. ADI exports use 4-character locators. QRZ XML access is required. Automatic refresh runs after confirmed uploads and duplicates, using this XML login. The Logbook API key is separate. Enable secure login storage to restore XML access after restart. Disabling it removes the saved XML login; the Logbook API key is managed separately.');note.setWordWrap(True);layout.addWidget(note)
        row=QHBoxLayout();self.test=QPushButton('Test login');self.download=QPushButton('Download station details');self.stop=QPushButton('Stop')
        for button in (self.test,self.download,self.stop):row.addWidget(button)
        layout.addLayout(row)
        self.label=QLabel(client.cache_error or (preferences.message if preferences else '') or (enrichment.message if enrichment else '') or f'{len(client.positions)} QRZ station profiles cached.');self.label.setTextFormat(Qt.TextFormat.PlainText);self.label.setWordWrap(True);layout.addWidget(self.label)
        close=QDialogButtonBox(QDialogButtonBox.StandardButton.Close|QDialogButtonBox.StandardButton.Cancel)
        close.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.accept)
        close.button(QDialogButtonBox.StandardButton.Cancel).clicked.connect(self.reject);layout.addWidget(close)
        self.test.clicked.connect(self.test_login);self.download.clicked.connect(self.download_positions);self.stop.clicked.connect(client.cancel)
        self.enabled.toggled.connect(self.save_preferences)
        if preferences:preferences.notice.connect(self.label.setText)
        if enrichment:enrichment.notice.connect(self.label.setText)
        client.status.connect(self.label.setText);client.busy_changed.connect(self.set_busy);self.set_busy(client.busy)
    def remember_changed(self,enabled):
        if not self.preferences:return
        try:self.preferences.set_remember(enabled)
        except RuntimeError as error:
            self.remember_login.blockSignals(True);self.remember_login.setChecked(self.preferences.remember);self.remember_login.blockSignals(False)
            self.label.setText(str(error));QMessageBox.warning(self,'XML login not saved',str(error))
    def save_preferences(self):
        if not self.preferences:self.settings.setValue('qrz/username',self.username.text().strip())
        self.settings.setValue('qrz/enabled',self.enabled.isChecked())
        was_enabled=self.settings.value('qrz/refresh_after_upload',True,type=bool)
        self.settings.setValue('qrz/refresh_after_upload',self.after_upload.isChecked())
        self.client.changed.emit()
        if was_enabled!=self.after_upload.isChecked():self.client.preferences_changed.emit()
    def configure(self):
        self.save_preferences()
        try:
            if self.preferences:self.preferences.configure(self.username.text(),self.password.text())
            else:self.client.credentials(self.username.text().strip(),self.password.text())
        except RuntimeError as error:
            self.label.setText(str(error));QMessageBox.warning(self,'XML login not saved',str(error));return False
        return True
    def test_login(self):
        if self.configure():self.client.test_login()
    def download_positions(self):
        if not self.configure():return
        calls=self.calls(self.scope.currentIndex()==1)
        if not calls:self.label.setText('No stations in this selection.');return
        self.client.start(calls,self.refresh.isChecked())
    def set_busy(self,busy):
        for widget in (self.test,self.download,self.username,self.password,self.scope,self.refresh,self.remember_login):widget.setEnabled(not busy)
        self.remember_login.setEnabled(not busy and self.preferences is not None)
        self.stop.setEnabled(busy)
    def done(self,result):
        if result==QDialog.DialogCode.Rejected or self.configure():super().done(result)
