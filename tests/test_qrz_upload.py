import os,sys,unittest,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtCore import QSettings
from unittest.mock import patch
from core import value
from test_core import record
from qrz_upload import QrzUploader,QrzUploadDialog,prepare_records,parse_response


def qso(call='TEST1'):
    r=record(call=call);r['MODE']=('FT8','');return r


class UploadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def client(self):
        c=QrzUploader();c.configure('private-key');c.verified=True;return c
    def test_prepare_preserves_corrections_and_checks_station(self):
        r=qso();r['NAME']=('A&B + C','');r['APP_CUSTOM']=('x<EOR>y','S')
        prepared=prepare_records([r],'OK2IKT')
        self.assertIn('<STATION_CALLSIGN:6>OK2IKT',prepared[0]['adif'])
        self.assertIn('<APP_CUSTOM:7:S>x<EOR>y',prepared[0]['adif'])
        self.assertNotIn('STATION_CALLSIGN',r)
        r['STATION_CALLSIGN']=('OTHER','')
        with self.assertRaises(ValueError):prepare_records([r],'OK2IKT')
        with self.assertRaises(ValueError):prepare_records([], 'OK2IKT')
        r=qso();r['QSO_DATE']=('20260230','')
        with self.assertRaises(ValueError):prepare_records([r],'OK2IKT')
    def test_response_decoding(self):
        self.assertEqual(parse_response(b'RESULT=FAIL&REASON=duplicate+QSO')['REASON'],'duplicate QSO')
        self.assertEqual(parse_response(b'RESULT=OK&COUNT=1&LOGID=123')['COUNT'],'1')
        with self.assertRaises(ValueError):parse_response(b'<html>not an API response</html>')
    def test_success_duplicate_and_rejection_no_replace(self):
        c=self.client();requests=[];responses=[{'RESULT':'OK','COUNT':'1','LOGID':'23'},{'RESULT':'FAIL','REASON':'duplicate QSO'},{'RESULT':'FAIL','REASON':'date outside logbook range'}]
        def post(params,callback,failed):requests.append(params);callback(responses.pop(0))
        c.post=post;c.start(prepare_records([qso('ONE'),qso('TWO'),qso('THREE')],'OK2IKT'),'OK2IKT')
        while c.busy:c.timer.stop();c.send_next()
        self.assertEqual([r['status'] for r in c.results],['Uploaded','Duplicate','Rejected'])
        self.assertTrue(all(p['ACTION']=='INSERT' and 'OPTION' not in p for p in requests))
        self.assertTrue(all(p['KEY']=='private-key' for p in requests))
        self.assertFalse(any('private-key' in r['detail'] for r in c.results))
    def test_network_uncertainty_stops_without_retry(self):
        c=self.client();requests=[]
        def post(params,callback,failed):requests.append(params);failed('Network error')
        c.post=post;c.start(prepare_records([qso('ONE'),qso('TWO')],'OK2IKT'),'OK2IKT')
        self.assertFalse(c.busy);self.assertEqual(len(requests),1)
        self.assertEqual([r['status'] for r in c.results],['Unknown','Not sent'])
    def test_stop_waits_for_current_response(self):
        c=self.client();pending=[]
        def post(params,callback,failed):c.reply=object();pending.append(callback)
        c.post=post;c.start(prepare_records([qso('ONE'),qso('TWO')],'OK2IKT'),'OK2IKT')
        c.stop_after_current();self.assertTrue(c.busy)
        c.reply=None;pending.pop()({'RESULT':'OK','COUNT':'1','LOGID':'99'})
        self.assertFalse(c.busy);self.assertEqual([r['status'] for r in c.results],['Uploaded','Not sent'])
    def test_status_verification_and_target_mismatch(self):
        c=QrzUploader();c.configure('secret');requests=[]
        def post(params,callback,failed):requests.append(params);callback({'RESULT':'OK','DATA':'CALLSIGN=OK2IKT&BOOKNAME=Main'})
        c.post=post;c.check_key()
        self.assertEqual(requests,[{'KEY':'secret','ACTION':'STATUS'}]);self.assertTrue(c.verified)
        self.assertEqual(c.book_station,'OK2IKT')
        with self.assertRaises(ValueError):c.start(prepare_records([qso()],'OTHER'),'OTHER')
        c.configure('new-secret');self.assertFalse(c.verified)
    def test_declining_confirmation_never_uploads_or_persists_key(self):
        with tempfile.TemporaryDirectory() as directory:
            settings=QSettings(str(Path(directory)/'settings.ini'),QSettings.Format.IniFormat)
            c=self.client();dialog=QrzUploadDialog(None,c,settings,lambda selected:[qso()])
            dialog.station.setText('OK2IKT')
            with patch.object(c,'start') as start,patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No):
                dialog.review();start.assert_not_called()
            settings.sync()
            self.assertFalse(any('key' in k.lower() for k in settings.allKeys()))
            dialog.close()
