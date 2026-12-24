import os,sys,tempfile,unittest
from copy import deepcopy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtCore import Qt,QSettings
from unittest.mock import patch
from core import value
from test_qrz_upload import qso
from qrz_upload import QrzUploader,QrzUploadDialog,prepare_records
from qrz_auto import UploadLedger,AutoUpload,destination_id


class AutoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def environment(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        client=QrzUploader();client.configure('secret-api-key');client.verified=True
        ledger=UploadLedger(Path(folder.name)/'history.json')
        state={'source':'test-log.adi','original':[qso('OLD')],'conflicts':False}
        def provider():return state['source'],state['original'],state.get('corrected',state['original']),state['conflicts']
        automatic=AutoUpload(client,ledger,provider)
        self.addCleanup(automatic.timer.stop)
        return folder,client,ledger,state,automatic
    def test_only_new_records_and_persistent_checkmark(self):
        folder,c,ledger,state,auto=self.environment();sent=[]
        def post(params,callback,failed):sent.append(params);callback({'RESULT':'OK','COUNT':'1','LOGID':'1'})
        c.post=post;auto.enable('OK2IKT');auto.timer.stop();auto.tick();self.assertEqual(sent,[])
        state['original'].append(qso('NEW'));auto.tick();self.assertEqual(len(sent),1)
        self.assertIn('NEW',sent[0]['ADIF']);self.assertNotIn('OLD',sent[0]['ADIF'])
        receipt=ledger.receipt(state['original'][1]);self.assertEqual(receipt['status'],'Uploaded')
        restored=UploadLedger(ledger.path);self.assertEqual(restored.receipt(state['original'][1])['status'],'Uploaded')
        self.assertNotIn('secret-api-key',ledger.path.read_text())
        corrected=qso('NEW');corrected['RST_SENT']=('-07','');self.assertEqual(restored.receipt(corrected),{})
        restored.select('another-key');self.assertEqual(restored.receipt(state['original'][1]),{})
    def test_include_existing_skips_receipts_and_marks_duplicates_separately(self):
        _,c,ledger,state,auto=self.environment();state['original'].append(qso('NEW'))
        row=prepare_records([state['original'][0]],'OK2IKT')[0];row.update(status='Uploaded',detail='QRZ log ID: 1');ledger.mark(c.key,row,'OK2IKT')
        sent=[]
        def post(params,callback,failed):sent.append(params);callback({'RESULT':'FAIL','REASON':'duplicate QSO'})
        c.post=post;auto.enable('OK2IKT',True);auto.timer.stop();auto.tick()
        self.assertEqual(len(sent),1);self.assertIn('NEW',sent[0]['ADIF'])
        self.assertEqual(ledger.receipt(state['original'][1])['status'],'Duplicate')
        auto.tick();self.assertEqual(len(sent),1)
    def test_unknown_stops_automatic_and_is_not_blindly_retried(self):
        _,c,ledger,state,auto=self.environment();sent=[]
        def post(params,callback,failed):sent.append(params);failed('Timed out')
        c.post=post;auto.enable('OK2IKT');auto.timer.stop();state['original'].append(qso('NEW'));auto.tick()
        self.assertFalse(auto.enabled);self.assertEqual(ledger.receipt(state['original'][1])['status'],'Unknown')
        auto.enable('OK2IKT',True);auto.timer.stop();auto.tick()
        # OLD was not attempted earlier; NEW with an uncertain receipt is never retried automatically.
        self.assertEqual(len(sent),2);self.assertIn('OLD',sent[-1]['ADIF'])
    def test_append_while_busy_is_caught_after_current_batch(self):
        _,c,ledger,state,auto=self.environment();pending=[];sent=[]
        def post(params,callback,failed):c.reply=object();sent.append(params);pending.append(callback)
        c.post=post;auto.enable('OK2IKT');auto.timer.stop();state['original'].append(qso('ONE'));auto.tick()
        state['original'].append(qso('TWO'));auto.tick();self.assertEqual(len(sent),1)
        c.reply=None;pending.pop(0)({'RESULT':'OK','COUNT':'1','LOGID':'1'});auto.tick()
        self.assertEqual(len(sent),2);self.assertIn('TWO',sent[-1]['ADIF'])
        c.reply=None;pending.pop(0)({'RESULT':'OK','COUNT':'1','LOGID':'2'})
    def test_truncation_source_change_and_conflicts_pause(self):
        for action in ('truncate','source','conflict'):
            _,c,ledger,state,auto=self.environment();sent=[];c.post=lambda *args:sent.append(args)
            auto.enable('OK2IKT');auto.timer.stop()
            if action=='truncate':state['original']=[]
            elif action=='source':state['source']='another-log.adi'
            else:state['conflicts']=True
            auto.tick();self.assertFalse(auto.enabled);self.assertFalse(sent)
    def test_table_checkmark_only_for_current_uploaded_details(self):
        from app import Table,COLUMNS
        _,c,ledger,state,auto=self.environment()
        row=prepare_records([qso()],'OK2IKT')[0];row.update(status='Uploaded',detail='QRZ log ID: 123');ledger.mark(c.key,row,'OK2IKT')
        model=Table();model.qrz_status_provider=ledger.receipt;model.replace([qso()])
        index=model.index(0,len(COLUMNS)-1)
        self.assertEqual(model.data(index,Qt.ItemDataRole.DisplayRole),'✓')
        row.update(status='Duplicate');ledger.mark(c.key,row,'OK2IKT')
        self.assertEqual(model.data(index,Qt.ItemDataRole.DisplayRole),'≈')
        changed=qso();changed['NAME']=('Corrected','');model.replace([changed])
        self.assertEqual(model.data(model.index(0,len(COLUMNS)-1),Qt.ItemDataRole.DisplayRole),'')
    def test_declined_auto_confirmation_never_enables(self):
        folder,c,ledger,state,auto=self.environment()
        settings=QSettings(str(Path(folder.name)/'settings.ini'),QSettings.Format.IniFormat)
        dialog=QrzUploadDialog(None,c,settings,lambda selected:state['original'],auto);dialog.station.setText('OK2IKT')
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No):dialog.auto_toggle.setChecked(True)
        self.assertFalse(auto.enabled);self.assertFalse(dialog.auto_toggle.isChecked());dialog.close()
