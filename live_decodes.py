"""Opt-in UDP live map feed. Decodes stay in memory and never become logged QSOs."""
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QUdpSocket, QHostAddress, QAbstractSocket
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QCheckBox,QComboBox,
                               QSpinBox,QLineEdit,QLabel,QDialogButtonBox,QMessageBox)
from wsjtx_udp import parse_datagram, heartbeat_reply, decoded_senders, callsign
from qrz_data import normalized_grid
from bands import frequency_band


@dataclass
class LiveConfig:
    enabled: bool = False
    port: int = 2237
    transport: str = 'localhost'
    group: str = '239.255.0.1'
    instance: str = ''
    lifetime: int = 300

    def validate(self):
        if not 0 <= self.port <= 65535: raise ValueError('UDP port must be between 1 and 65535.')
        if not 60 <= self.lifetime <= 1800: raise ValueError('Visibility must be between 1 and 30 minutes.')
        if self.transport not in ('localhost','multicast'): raise ValueError('Unknown UDP transport.')
        if self.transport == 'multicast':
            address=QHostAddress(self.group)
            if address.protocol()!=QAbstractSocket.NetworkLayerProtocol.IPv4Protocol or not address.isMulticast():
                raise ValueError('Enter an IPv4 multicast group, for example 239.255.0.1.')
        if len(self.instance.encode('utf-8'))>128: raise ValueError('Instance ID is too long.')
        return self

    @classmethod
    def load(cls,settings):
        try:
            config=cls(settings.value('live/enabled',False,type=bool),settings.value('live/port',2237,type=int),
                       settings.value('live/transport','localhost'),settings.value('live/group','239.255.0.1'),
                       settings.value('live/instance',''),settings.value('live/lifetime',300,type=int))
            if config.port==0: config.port=2237
            return config.validate()
        except (ValueError,TypeError,AttributeError,OverflowError):return cls()

    def save(self,settings):
        for name in ('enabled','port','transport','group','instance','lifetime'):
            settings.setValue('live/'+name,getattr(self,name))
        settings.sync()


class LiveReceiver(QObject):
    changed=Signal()

    def __init__(self,parent=None,clock=time.monotonic):
        super().__init__(parent)
        self.clock=clock;self.config=LiveConfig();self.socket=QUdpSocket(self)
        self.socket.readyRead.connect(self.drain)
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick)
        self.spots={};self.peers={};self.active=None;self.error=''

    def start(self,config):
        config=replace(config).validate();self.stop();self.config=config
        if not config.enabled:return
        if config.transport=='multicast':
            bound=self.socket.bind(QHostAddress(QHostAddress.SpecialAddress.AnyIPv4),config.port,
                 QAbstractSocket.BindFlag.ShareAddress|QAbstractSocket.BindFlag.ReuseAddressHint)
            if bound and not self.socket.joinMulticastGroup(QHostAddress(config.group)):
                self.error='Could not join multicast group: '+self.socket.errorString();self.socket.close()
        else:
            bound=self.socket.bind(QHostAddress('127.0.0.1'),config.port,QAbstractSocket.BindFlag.DontShareAddress)
        if not bound:self.error=f'UDP port {config.port} could not be opened: '+self.socket.errorString()
        self.timer.start(1000);self.changed.emit()

    def stop(self):
        self.socket.close();self.timer.stop();self.spots.clear();self.peers.clear()
        self.active=None;self.error='';self.config.enabled=False;self.changed.emit()

    @property
    def status(self):return self.peers.get(self.active,{})

    @property
    def band(self):return frequency_band(self.status.get('frequency',0))

    def drain(self):
        for _ in range(100):
            if not self.socket.hasPendingDatagrams():break
            data,address,port=self.socket.readDatagram(65535)
            self.feed(bytes(data),address.toString(),port)
        if self.socket.hasPendingDatagrams():QTimer.singleShot(0,self.drain)

    def feed(self,data,address='127.0.0.1',port=12345):
        if not self.config.enabled:return
        try:packet=parse_datagram(data)
        except (ValueError,UnicodeError):return
        if packet is None:return
        if self.config.instance and packet['identity']!=self.config.instance:return
        key=(address,packet['identity']);now=self.clock();kind=packet['kind']
        if kind==0:
            if key in self.peers:self.peers[key]['seen']=now
            # Protocol negotiation only: never send radio-control or replay requests.
            if self.socket.localPort():
                self.socket.writeDatagram(heartbeat_reply(packet['identity'],packet['schema']),QHostAddress(address),port)
            return
        if kind==1:
            if key not in self.peers and len(self.peers)>=64:
                oldest=min((k for k in self.peers if k!=self.active),key=lambda k:self.peers[k]['seen'])
                self.peers.pop(oldest)
            self.peers[key]=dict(packet,seen=now)
            if self.active is None or (self.active!=key and now-self.status.get('seen',0)>90):self.active=key
            self.changed.emit();return
        if kind in (3,6):
            self.spots={k:v for k,v in self.spots.items() if v['peer']!=key}
            if kind==6:
                self.peers.pop(key,None)
                if key==self.active:self.active=None
            self.changed.emit();return
        if kind not in (2,10) or key!=self.active:return
        self.peers[key]['seen']=now
        if not packet['new'] or packet.get('off_air') or not self.band:return
        if kind==10:
            sender=callsign(packet['call']);senders=[(sender,normalized_grid(packet['grid']))] if sender else []
            frequency=packet['frequency'];mode='WSPR'
            if frequency_band(frequency)!=self.band:return
        else:
            senders=decoded_senders(packet['message']);frequency=self.status['frequency']+packet['offset'];mode=self.status['mode'] or packet['mode']
        for call,grid in senders:
            if call==self.status.get('de_call','').strip().upper():continue
            grid_source='Decoded grid'
            if not grid:
                previous=[s for s in self.spots.values() if s['peer']==key and s['call']==call and s['grid'] and now-s['seen']<self.config.lifetime]
                if previous:
                    old=max(previous,key=lambda s:s['seen']);grid=old['grid'];grid_source=old['grid_source']
                elif call==self.status.get('dx_call','').strip().upper():
                    grid=normalized_grid(self.status.get('dx_grid',''));grid_source='WSJT-X DX grid'
            spot_key=(key,call,self.band)
            self.spots[spot_key]=dict(peer=key,call=call,grid=grid,grid_source=grid_source,band=self.band,
                  frequency=frequency,mode=mode,snr=packet['snr'],message=packet.get('message','WSPR'),
                  low_confidence=packet.get('low_confidence',False),seen=now,
                  utc=datetime.now(timezone.utc).strftime('%H:%M:%S'))
        while len(self.spots)>5000:self.spots.pop(min(self.spots,key=lambda k:self.spots[k]['seen']))
        if senders:self.changed.emit()

    def visible_spots(self):
        now=self.clock()
        return [s for s in self.spots.values() if s['peer']==self.active and s['band']==self.band and now-s['seen']<self.config.lifetime]

    def tick(self):
        now=self.clock();self.spots={k:v for k,v in self.spots.items() if now-v['seen']<self.config.lifetime}
        self.changed.emit()

    def description(self,mapped,heard):
        if self.error:return 'Live decodes · '+self.error
        if not self.config.enabled:return 'Live decodes off'
        endpoint=('127.0.0.1' if self.config.transport=='localhost' else self.config.group)+':'+str(self.socket.localPort() or self.config.port)
        if not self.status:return 'Live UDP '+endpoint+' · Waiting for WSJT-X status…'
        band=self.band or 'Unknown band';identity=' '.join(self.active[1].split())
        text=f'Live {band} · {self.status["frequency"]/1e6:.6f} MHz · {mapped} mapped / {heard} heard · {identity}'
        current=self.visible_spots()
        if current:text+=' · Last decode '+max(current,key=lambda s:s['seen'])['utc']+' UTC'
        if self.clock()-self.status['seen']>60:text+=' · No recent UDP traffic'
        return text


class LiveDialog(QDialog):
    def __init__(self,parent,config,apply):
        super().__init__(parent);self.apply=apply;self.setWindowTitle('Live WSJT-X decodes · UDP');self.resize(570,400)
        layout=QVBoxLayout(self);self.enabled=QCheckBox('Show live decoded stations');self.enabled.setChecked(config.enabled);layout.addWidget(self.enabled)
        form=QFormLayout();self.transport=QComboBox();self.transport.addItems(['Local computer (127.0.0.1)','IPv4 multicast']);self.transport.setCurrentIndex(config.transport=='multicast');form.addRow('UDP transport',self.transport)
        self.port=QSpinBox();self.port.setRange(1,65535);self.port.setValue(config.port);form.addRow('UDP port',self.port)
        self.group=QLineEdit(config.group);form.addRow('Multicast group',self.group)
        self.instance=QLineEdit(config.instance);self.instance.setPlaceholderText('Automatic · first WSJT-X instance');form.addRow('WSJT-X instance ID',self.instance)
        self.minutes=QSpinBox();self.minutes.setRange(1,30);self.minutes.setSuffix(' min');self.minutes.setValue(config.lifetime//60);form.addRow('Visible after last decode',self.minutes)
        layout.addLayout(form);self.transport.currentIndexChanged.connect(lambda index:self.group.setEnabled(index==1));self.group.setEnabled(self.transport.currentIndex()==1)
        note=QLabel('In WSJT-X → Settings → Reporting, set the UDP Server address and port to match this dialog. For localhost use 127.0.0.1. If another app uses the port, choose another port or a shared multicast group in WSJT-X and every listener. The live layer follows the currently tuned band automatically. No radio-control requests are sent.');note.setWordWrap(True);layout.addWidget(note)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(self.save);buttons.rejected.connect(self.reject);layout.addWidget(buttons)

    def save(self):
        config=LiveConfig(self.enabled.isChecked(),self.port.value(),'multicast' if self.transport.currentIndex() else 'localhost',self.group.text().strip(),self.instance.text().strip(),self.minutes.value()*60)
        try:config.validate()
        except ValueError as error:QMessageBox.warning(self,'Invalid live decoder settings',str(error));return
        self.apply(config);self.accept()
