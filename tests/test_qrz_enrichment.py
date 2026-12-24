import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication
from core import value, export_adi
from qrz import QrzClient
from qrz_upload import QrzUploader, prepare_records
from qrz_enrichment import UploadEnrichment


def row(call='TEST1', status='Uploaded'):
    return {'status':status,'record':{'CALL':(call,'')}}


def response(call):
    return {'Session':{'Key':'xml-session'},'Callsign':{'call':call,'fname':'Alice','name':'Example','grid':'JO70CD12','geoloc':'grid'}}


class EnrichmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def setup_queue(self, directory):
        settings=QSettings(str(Path(directory)/'settings.ini'),QSettings.Format.IniFormat)
        client=QrzClient(Path(directory)/'cache.json');uploader=QrzUploader()
        enrichment=UploadEnrichment(client,uploader,settings)
        return settings,client,uploader,enrichment

    def test_only_confirmed_uploads_and_duplicates_queue_without_xml_login(self):
        with tempfile.TemporaryDirectory() as d:
            settings,c,u,e=self.setup_queue(d)
            for status in ('Rejected','Unknown','Not sent','Pending','Sending'):
                u.row_finished.emit(row(status=status))
            self.app.processEvents();self.assertEqual(e.pending,[])
            u.row_finished.emit(row());u.row_finished.emit(row('TEST1','Duplicate'));u.row_finished.emit(row('TEST2','Duplicate'))
            self.app.processEvents();self.assertEqual(e.pending,['TEST1','TEST2']);self.assertFalse(c.busy)
            self.assertIn('XML username',e.message)
            self.assertEqual(json.loads(settings.value('qrz/pending_profile_refresh')),['TEST1','TEST2'])
            settings.setValue('qrz/refresh_after_upload',False);u.row_finished.emit(row('TEST3'));self.assertNotIn('TEST3',e.pending)

    def test_queue_restores_and_cached_profile_is_refreshed_after_login(self):
        with tempfile.TemporaryDirectory() as d:
            settings,c,u,e=self.setup_queue(d);u.row_finished.emit(row());self.app.processEvents()
            c2=QrzClient(Path(d)/'cache.json');u2=QrzUploader();e2=UploadEnrichment(c2,u2,settings)
            c2.positions['TEST1']={'schema':2,'name':'Old name','grid':'JO70','source':'grid'}
            requests=[]
            def post(params,callback):
                requests.append(params)
                callback(response('TEST1') if 'callsign' in params else {'Session':{'Key':'xml-session'}})
            c2.post=post;c2.credentials('xml-user','xml-password');self.app.processEvents()
            c2.timer.stop();c2.next_call();c2.timer.stop();c2.next_call()
            self.assertEqual([p['callsign'] for p in requests if 'callsign' in p],['TEST1'])
            self.assertEqual(c2.positions['TEST1']['name'],'Alice Example');self.assertEqual(c2.positions['TEST1']['grid'],'JO70CD12')
            self.assertEqual(e2.pending,[]);self.assertEqual(json.loads(settings.value('qrz/pending_profile_refresh')),[])
            self.assertNotIn('xml-password',Path(d,'settings.ini').read_text());self.assertNotIn('xml-password',Path(d,'cache.json').read_text())

    def test_busy_manual_lookup_not_interrupted_and_calls_deduplicated(self):
        with tempfile.TemporaryDirectory() as d:
            settings,c,u,e=self.setup_queue(d);requests=[];callbacks=[]
            c.post=lambda params,callback:(requests.append(params),callbacks.append(callback))
            c.credentials('user','password');c.key='xml-session';c.start(['MANUAL'])
            u.row_finished.emit(row('TEST1'));u.row_finished.emit(row('TEST1'));self.app.processEvents()
            self.assertEqual([p.get('callsign') for p in requests],['MANUAL'])
            callbacks.pop(0)(response('MANUAL'));c.timer.stop();c.next_call();e.kick()
            self.assertEqual([p.get('callsign') for p in requests],['MANUAL','TEST1'])
            callbacks.pop(0)(response('TEST1'));c.timer.stop();c.next_call()
            self.assertFalse(e.pending);self.assertFalse(c.busy)

    def test_lookup_failure_keeps_queue_and_stop_pauses_without_retry(self):
        with tempfile.TemporaryDirectory() as d:
            settings,c,u,e=self.setup_queue(d);requests=[]
            c.post=lambda params,callback:(requests.append(params),c.finish('Network unavailable'))
            c.credentials('user','password');c.key='xml-session';u.row_finished.emit(row());self.app.processEvents()
            self.assertEqual(len(requests),1);self.assertEqual(e.pending,['TEST1']);self.assertTrue(e.paused)
            e.kick();self.assertEqual(len(requests),1)
            self.assertIn('QSO upload was kept',e.message)
            e.resume();e.kick();c.cancel();e.kick();self.assertTrue(e.paused)

    def test_real_upload_updates_table_map_and_keeps_receipt(self):
        from app import Window
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);log=p/'wsjtx_log.adi'
            record={'CALL':('TEST1',''),'QSO_DATE':('20261224',''),'TIME_ON':('120000',''),'BAND':('20m',''),'MODE':('FT8','')}
            log.write_text(export_adi([record]));original=log.read_bytes()
            settings=QSettings(str(p/'settings.ini'),QSettings.Format.IniFormat);settings.setValue('path',str(log))
            with patch.dict(os.environ,{'WSJTX_VIEWER_QRZ_DIR':str(p/'qrz'),'WSJTX_VIEWER_DRAFT_DIR':str(p/'drafts'),'WSJTX_VIEWER_CACHE_DIR':str(p/'map')}):
                w=Window(settings);w.timer.stop();w.logger_timer.stop();w.map.source.setCurrentText('Offline')
                w.qrz.post=lambda params,callback:callback(response(params['callsign']))
                w.qrz.credentials('user','password');w.qrz.key='xml-session'
                uploader=w.qrz_uploader;uploader.configure('upload-key');uploader.verified=True
                w.upload_ledger.select(uploader.key)
                uploader.post=lambda params,callback,failed:callback({'RESULT':'OK','COUNT':'1','LOGID':'123'})
                uploader.start(prepare_records([record],'OK2IKT'),'OK2IKT');self.app.processEvents()
                w.qrz.timer.stop();w.qrz.next_call()
                self.assertEqual(w.model.data(w.model.index(0,9),Qt.ItemDataRole.DisplayRole),'Alice Example')
                self.assertEqual(w.model.data(w.model.index(0,8),Qt.ItemDataRole.DisplayRole),'JO70CD12')
                self.assertEqual(w.model.data(w.model.index(0,10),Qt.ItemDataRole.DisplayRole),'✓')
                self.assertIsNotNone(w.map.station_location(record));self.assertEqual(log.read_bytes(),original)
                self.assertFalse(value(w.records[0],'NAME'));self.assertFalse(w.enrichment.pending)
                self.assertEqual(w.qrz_button.text(),'QRZ.com…');w.close()
