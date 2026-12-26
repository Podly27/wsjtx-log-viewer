import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QByteArray,QDataStream,QIODevice,QSettings
from PySide6.QtNetwork import QUdpSocket,QHostAddress,QAbstractSocket
from PySide6.QtWidgets import QApplication,QFileDialog
from core import export_adi,parse_adi,value
from live_decodes import LiveConfig,LiveReceiver
from wsjtx_udp import parse_datagram,decoded_senders,heartbeat_reply,MAGIC
from bands import frequency_band


def frame(kind,identity='WSJT-X',schema=3,**fields):
    data=QByteArray();s=QDataStream(data,QIODevice.OpenModeFlag.WriteOnly)
    s.setVersion(QDataStream.Version.Qt_5_4 if schema==3 else QDataStream.Version.Qt_5_2)
    s.writeUInt32(MAGIC);s.writeUInt32(schema);s.writeUInt32(kind)
    text=lambda v:s.writeBytes(v.encode('utf-8'))
    text(identity)
    if kind==0:
        s.writeUInt32(3);text('WSJT-X');text('test')
    elif kind==1:
        s.writeUInt64(fields.get('frequency',14074000));text('FT8');text(fields.get('dx_call',''));text('-10');text('FT8')
        s.writeBool(False);s.writeBool(False);s.writeBool(True);s.writeUInt32(1500);s.writeUInt32(1500)
        text(fields.get('de_call','MY0CALL'));text('JO70');text(fields.get('dx_grid',''))
        s.writeBool(False);text('');s.writeBool(False) # backward-compatible extra status fields
    elif kind in (2,10):
        s.writeBool(fields.get('new',True));s.writeUInt32(12345000);s.writeInt32(-12);s.writeFloat(.2)
        if kind==2:
            s.writeUInt32(1200);text('~');text(fields.get('message','CQ K1ABC FN31'))
            s.writeBool(fields.get('low_confidence',False));s.writeBool(fields.get('off_air',False))
        else:
            s.writeUInt64(fields.get('frequency',14097100));s.writeInt32(-1);text('K1ABC');text('FN31');s.writeInt32(37);s.writeBool(fields.get('off_air',False))
    return bytes(data)


def pump(condition,seconds=2):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        QApplication.processEvents()
        if condition():return True
        time.sleep(.005)
    return bool(condition())


class LiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def receiver(self):
        now=[0.];r=LiveReceiver(clock=lambda:now[0]);r.config=LiveConfig(enabled=True)
        self.addCleanup(r.stop)
        return r,now

    def test_qt_wire_format_schema_two_three_status_decode_and_wspr(self):
        for schema in (2,3):
            status=parse_datagram(frame(1,schema=schema));self.assertEqual(status['frequency'],14074000)
            self.assertEqual(status['mode'],'FT8');self.assertEqual(status['de_call'],'MY0CALL')
            decoded=parse_datagram(frame(2,schema=schema));self.assertAlmostEqual(decoded['dt'],.2,places=5)
            self.assertEqual(decoded['snr'],-12);self.assertEqual(decoded['message'],'CQ K1ABC FN31')
        wspr=parse_datagram(frame(10));self.assertEqual(wspr['frequency'],14097100);self.assertEqual(wspr['call'],'K1ABC')
        self.assertEqual(parse_datagram(heartbeat_reply('WSJT-X',3))['kind'],0)

    def test_malformed_and_control_packets_ignored(self):
        r,now=self.receiver()
        for data in (b'',b'not UDP',frame(2)[:18],frame(2)[:-1],b'\0'*100):
            r.feed(data)
        self.assertFalse(r.spots)
        self.assertIsNone(parse_datagram(frame(4)))
        data=bytearray(frame(2));data[7]=9
        with self.assertRaises(ValueError):parse_datagram(bytes(data))

    def test_sender_not_addressee_and_ack_is_not_arctic_locator(self):
        self.assertEqual(decoded_senders('CQ DX K1ABC FN31'),[('K1ABC','FN31')])
        self.assertEqual(decoded_senders('MY0CALL DL1ABC JO70'),[('DL1ABC','JO70')])
        self.assertEqual(decoded_senders('MY0CALL DL1ABC RR73'),[('DL1ABC','')])
        self.assertEqual(decoded_senders('MY0CALL DL1ABC R-10'),[('DL1ABC','')])
        self.assertEqual(decoded_senders('CQ DL/K1ABC/P JN89'),[('DL/K1ABC/P','JN89')])
        self.assertEqual(decoded_senders('DE G0XYZ R26'),[('G0XYZ','')])
        self.assertEqual(decoded_senders('K1ABC RR73; W9XYZ <KH1/KH7Z> -12'),[('KH1/KH7Z','')])
        self.assertFalse(decoded_senders('HELLO WORLD'));self.assertFalse(decoded_senders('MY0CALL <...> -10'))

    def test_current_band_expiry_refresh_and_no_replay_or_recordings(self):
        r,now=self.receiver();r.feed(frame(1));r.feed(frame(2));self.assertEqual(r.band,'20m')
        self.assertEqual(len(r.visible_spots()),1);now[0]=250
        r.feed(frame(2,message='MY0CALL K1ABC -10'))
        self.assertEqual(r.visible_spots()[0]['grid'],'FN31');self.assertEqual(len(r.spots),1)
        now[0]=300;r.feed(frame(1,frequency=7074000));self.assertEqual(r.band,'40m');self.assertFalse(r.visible_spots());self.assertNotIn('Last decode',r.description(0,0))
        r.feed(frame(2,message='CQ DL1ABC JO70'));self.assertEqual(r.visible_spots()[0]['band'],'40m')
        r.feed(frame(2,message='CQ REPLAY1 JO70',new=False));r.feed(frame(2,message='CQ WAV1 JO70',off_air=True))
        self.assertEqual(len(r.spots),2)
        now[0]=549;r.feed(frame(1));self.assertEqual(len(r.visible_spots()),1)
        now[0]=550;r.tick();self.assertFalse(r.visible_spots())
        now[0]=601;r.tick();self.assertFalse(r.spots)

    def test_instances_isolated_and_clear_close(self):
        r,now=self.receiver();r.feed(frame(1,identity='A'));r.feed(frame(1,identity='B',frequency=7074000))
        r.feed(frame(2,identity='B'));self.assertFalse(r.spots)
        r.feed(frame(2,identity='A'));self.assertEqual(len(r.visible_spots()),1)
        r.feed(frame(3,identity='A'));self.assertFalse(r.visible_spots())
        r.feed(frame(6,identity='A'));r.feed(frame(1,identity='B',frequency=7074000));r.feed(frame(2,identity='B'))
        self.assertEqual(r.band,'40m');self.assertEqual(len(r.visible_spots()),1)
        r.config.instance='A';r.feed(frame(2,identity='B',message='CQ OTHER1 JO70'));self.assertEqual(len(r.spots),1)

    def test_wspr_and_status_dx_grid_fallback(self):
        r,now=self.receiver();r.feed(frame(1,dx_call='DL1ABC',dx_grid='JO70CD'))
        r.feed(frame(2,message='MY0CALL DL1ABC RR73'))
        self.assertEqual(r.visible_spots()[0]['grid'],'JO70CD')
        r.feed(frame(10));self.assertEqual(len(r.visible_spots()),2)
        self.assertEqual(next(s for s in r.visible_spots() if s['call']=='K1ABC')['mode'],'WSPR')
        self.assertEqual(frequency_band(50313000),'6m');self.assertEqual(frequency_band(144174000),'2m')
        self.assertEqual(frequency_band(432174000),'70cm');self.assertFalse(frequency_band(123))

    def test_real_local_udp_and_only_heartbeat_reply(self):
        r=LiveReceiver();self.addCleanup(r.stop);r.start(LiveConfig(enabled=True,port=0))
        self.assertFalse(r.error);port=r.socket.localPort();self.assertGreater(port,0)
        sender=QUdpSocket();self.addCleanup(sender.close);sender.bind(QHostAddress('127.0.0.1'),0)
        sender.writeDatagram(frame(0),QHostAddress('127.0.0.1'),port)
        self.assertTrue(pump(sender.hasPendingDatagrams));reply=sender.readDatagram(65535)[0]
        self.assertEqual(parse_datagram(bytes(reply))['kind'],0)
        sender.writeDatagram(frame(1),QHostAddress('127.0.0.1'),port)
        sender.writeDatagram(frame(2),QHostAddress('127.0.0.1'),port)
        self.assertTrue(pump(lambda:len(r.visible_spots())==1));self.assertEqual(r.band,'20m')
        self.assertFalse(sender.hasPendingDatagrams()) # no Reply/HaltTx/FreeText commands
        r.stop();self.assertFalse(r.spots);self.assertEqual(r.socket.localPort(),0)

    def test_settings_validation_and_busy_port(self):
        with tempfile.TemporaryDirectory() as d:
            settings=QSettings(str(Path(d)/'settings.ini'),QSettings.Format.IniFormat)
            config=LiveConfig(True,2238,'multicast','239.255.0.1','Rig 2',300);config.save(settings)
            self.assertEqual(LiveConfig.load(settings),config)
        with self.assertRaises(ValueError):LiveConfig(transport='multicast',group='127.0.0.1').validate()
        with self.assertRaises(ValueError):LiveConfig(lifetime=0).validate()
        first=LiveReceiver();second=LiveReceiver();self.addCleanup(first.stop);self.addCleanup(second.stop)
        first.start(LiveConfig(True,0));second.start(LiveConfig(True,first.socket.localPort()))
        self.assertIn('could not be opened',second.error)

    def test_gui_live_layer_search_and_log_export_stay_separate(self):
        from app import Window
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);log=p/'wsjtx_log.adi';original=export_adi([{'CALL':('LOG1',''),'GRIDSQUARE':('JO70',''),'BAND':('40m','')}]);log.write_text(original)
            settings=QSettings(str(p/'settings.ini'),QSettings.Format.IniFormat);settings.setValue('path',str(log))
            with patch.dict(os.environ,{'WSJTX_VIEWER_QRZ_DIR':str(p/'qrz'),'WSJTX_VIEWER_DRAFT_DIR':str(p/'drafts'),'WSJTX_VIEWER_CACHE_DIR':str(p/'map')}):
                w=Window(settings);w.timer.stop();w.logger_timer.stop();w.map.source.setCurrentText('Offline');self.app.processEvents()
                w.apply_live(LiveConfig(True,0));w.live_receiver.feed(frame(1));w.live_receiver.feed(frame(2))
                self.assertIn('Live 20m',w.live_status.text());self.assertEqual(len(w.map.live_points),1)
                self.assertEqual(w.model.rowCount(),1);self.assertEqual(value(w.model.records[0],'CALL'),'LOG1')
                self.assertFalse(w.enrichment.pending);self.assertFalse(w.qrz_uploader.busy)
                w.qrz.positions={'TEST2':{'name':'Cached name','grid':'JN89AB12','source':'grid'},'LOG1':{'grid':'FN31','source':'grid'}};w.refresh_qrz()
                w.live_receiver.feed(frame(2,message='MY0CALL LOG1 -10'))
                w.live_receiver.feed(frame(2,message='CQ TEST2'))
                w.live_receiver.feed(frame(2,message='CQ UNKNOWN1'))
                self.assertEqual(len(w.map.live_points),3);self.assertIn('3 mapped / 4 heard',w.live_status.text())
                self.assertEqual(next(s for s in w.map.live_points if s['call']=='LOG1')['location_source'],'Cached QRZ profile · FN31')
                self.assertFalse(w.qrz.busy);self.assertFalse(w.enrichment.pending)
                output=p/'export.adi'
                w.live_only.setChecked(True)
                self.assertFalse(w.map.points);self.assertEqual(w.map.band_legend()[0][0],'20m')
                self.assertEqual(len(w.map.live_points),3);self.assertEqual(w.model.rowCount(),1)
                self.assertTrue(settings.value('map/live_only',False,type=bool))
                w.refresh();self.assertFalse(w.map.points)
                with patch.object(QFileDialog,'getSaveFileName',return_value=(str(output),'')):w.export()
                self.assertEqual([value(r,'CALL') for r in parse_adi(output.read_text())],['LOG1'])
                self.assertEqual(log.read_text(),original)
                w.live_only.setChecked(False);self.assertEqual(len(w.map.points),1)
                w.callsign_search.setText('K1');self.assertEqual(w.model.rowCount(),0);self.assertEqual(len(w.map.live_points),1)
                w.callsign_search.setText('NOMATCH');self.assertFalse(w.map.live_points)
                w.live_toggle.setChecked(False);self.assertFalse(w.live_receiver.config.enabled);self.assertFalse(w.map.live_points)
                w.close()

    def test_map_antenna_highlight_fade_expiry_and_band_legend(self):
        from app import Map
        from detailmap import detailed_map_class
        from core import grid_location
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'WSJTX_VIEWER_CACHE_DIR':d}):
            m=detailed_map_class(Map)();m.source.setCurrentText('Offline');m.grid_toggle.setChecked(False)
            m.resize(800,400);m.show();now=[0.]
            spot=dict(call='TEST1',location=grid_location('JO70'),band='20m',mode='FT8',snr=-12,
                      frequency=14075200,seen=0.,utc='12:00:00',message='CQ TEST1 JO70',location_source='Decoded grid · JO70')
            m.set_live_points([spot],300,lambda:now[0]);self.app.processEvents();highlight=m.grab().toImage()
            self.assertEqual(len(m.hit),1);self.assertIn('LIVE · TEST1',m.hit[0][1]);self.assertTrue(m.live_animation.isActive())
            self.assertEqual(m.band_legend()[0][0],'20m')
            now[0]=2;m.animate_live();faded=m.grab().toImage()
            self.assertFalse(m.live_animation.isActive());self.assertNotEqual(highlight,faded);self.assertEqual(len(m.hit),1)
            now[0]=300;m.grab();self.assertFalse(m.hit);self.assertFalse(m.band_legend());m.close()
