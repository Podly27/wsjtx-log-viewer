import os,sys,json,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings
from qrz_credentials import CredentialStore
from qrz_resume import UploadPreferences
from qrz_auto import UploadLedger,AutoUpload
from qrz_upload import QrzUploader
from test_qrz_upload import qso


class MemoryVault:
    def __init__(self):self.items={}
    def get_password(self,service,account):return self.items.get((service,account))
    def set_password(self,service,account,password):self.items[service,account]=password
    def delete_password(self,service,account):self.items.pop((service,account),None)


class ResumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setup_session(self,folder,vault,state):
        c=QrzUploader();ledger=UploadLedger(folder/'history.json')
        auto=AutoUpload(c,ledger,lambda:(state['source'],state['rows'],state['rows'],False))
        self.addCleanup(auto.timer.stop)
        settings=QSettings(str(folder/'settings.ini'),QSettings.Format.IniFormat)
        prefs=UploadPreferences(c,auto,settings,folder/'auto.json',CredentialStore(vault))
        return c,ledger,auto,settings,prefs
    def test_secure_key_and_auto_resume_with_offline_appends(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);vault=MemoryVault();state={'source':'test.adi','rows':[qso('OLD')]}
            c,ledger,auto,settings,prefs=self.setup_session(folder,vault,state)
            c.configure('private-secret-key');c.verified=True;auto.enable('OK2IKT');auto.timer.stop();prefs.shutdown()
            self.assertTrue(vault.items);self.assertTrue(json.loads((folder/'auto.json').read_text())['enabled'])
            for path in folder.iterdir():self.assertNotIn('private-secret-key',path.read_text())
            state['rows'].append(qso('NEW'))
            c2,ledger2,auto2,settings2,prefs2=self.setup_session(folder,vault,state);sent=[]
            def post(params,callback,failed):
                sent.append(params)
                if params['ACTION']=='STATUS':callback({'RESULT':'OK','DATA':'CALLSIGN=OK2IKT'})
                else:callback({'RESULT':'OK','COUNT':'1','LOGID':'23'})
            c2.post=post;prefs2.startup();auto2.timer.stop()
            self.assertTrue(auto2.enabled);self.assertEqual(c2.key,'private-secret-key')
            self.assertEqual([p['ACTION'] for p in sent],['STATUS'])
            auto2.tick();self.assertEqual([p['ACTION'] for p in sent],['STATUS','INSERT'])
            self.assertIn('NEW',sent[-1]['ADIF']);self.assertNotIn('OLD',sent[-1]['ADIF'])
            self.assertEqual(ledger2.receipt(state['rows'][1])['status'],'Uploaded')
    def test_locked_vault_never_falls_back_to_plaintext(self):
        class Locked(MemoryVault):
            def set_password(self,*args):raise RuntimeError('access denied: secret in backend exception')
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);state={'source':'test.adi','rows':[qso()]}
            c,ledger,auto,settings,prefs=self.setup_session(folder,Locked(),state)
            c.configure('real-secret-value');c.verified=True
            auto.enable('OK2IKT');auto.timer.stop()
            self.assertFalse(auto.enabled);self.assertFalse(settings.value('qrz/has_saved_key',False,type=bool))
            for path in folder.iterdir():self.assertNotIn('real-secret-value',path.read_text())
    def test_forget_key_removes_secret_and_resume_preference(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);vault=MemoryVault();state={'source':'test.adi','rows':[qso()]}
            c,ledger,auto,settings,prefs=self.setup_session(folder,vault,state)
            c.configure('private-key');c.verified=True;auto.enable('OK2IKT');auto.timer.stop()
            prefs.remember_key(False)
            self.assertFalse(vault.items);self.assertFalse(auto.enabled)
            self.assertFalse(json.loads((folder/'auto.json').read_text())['enabled'])
    def test_interrupted_upload_is_not_resent_after_restart(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);vault=MemoryVault();state={'source':'test.adi','rows':[qso('OLD')]}
            c,ledger,auto,settings,prefs=self.setup_session(folder,vault,state)
            c.configure('private-key');c.verified=True;auto.enable('OK2IKT');auto.timer.stop()
            state['rows'].append(qso('NEW'));c.post=lambda *args:None;auto.tick()
            self.assertEqual(ledger.receipt(state['rows'][1])['status'],'Sending')
            c2,ledger2,auto2,settings2,prefs2=self.setup_session(folder,vault,state);sent=[]
            def post(params,callback,failed):sent.append(params);callback({'RESULT':'OK','DATA':'CALLSIGN=OK2IKT'})
            c2.post=post;prefs2.startup();auto2.timer.stop()
            self.assertFalse(auto2.enabled);self.assertEqual([p['ACTION'] for p in sent],['STATUS'])
            self.assertEqual(ledger2.receipt(state['rows'][1])['status'],'Unknown')
    def test_failed_key_verification_never_restores_sending(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);vault=MemoryVault();state={'source':'test.adi','rows':[qso()]}
            c,ledger,auto,settings,prefs=self.setup_session(folder,vault,state)
            c.configure('private-key');c.verified=True;auto.enable('OK2IKT');auto.timer.stop();prefs.shutdown()
            c2,l2,a2,s2,p2=self.setup_session(folder,vault,state);sent=[]
            def post(params,callback,failed):sent.append(params);callback({'RESULT':'FAIL','REASON':'Invalid key'})
            c2.post=post;p2.startup();a2.timer.stop()
            self.assertFalse(a2.enabled);self.assertEqual([p['ACTION'] for p in sent],['STATUS'])

    def test_shutdown_mid_batch_resumes_only_not_sent_rows(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);vault=MemoryVault();state={'source':'test.adi','rows':[qso('OLD')]}
            c,ledger,auto,settings,prefs=self.setup_session(folder,vault,state)
            c.configure('private-key');c.verified=True;auto.enable('OK2IKT');auto.timer.stop()
            state['rows'].extend([qso('ONE'),qso('TWO')]);pending=[]
            def post(params,callback,failed):c.reply=object();pending.append(callback)
            c.post=post;auto.tick();prefs.prepare_shutdown();c.stop_after_current()
            c.reply=None;pending.pop()({'RESULT':'OK','COUNT':'1','LOGID':'1'});prefs.shutdown()
            self.assertTrue(json.loads((folder/'auto.json').read_text())['enabled'])
            c2,l2,a2,s2,p2=self.setup_session(folder,vault,state);sent=[]
            def again(params,callback,failed):
                sent.append(params)
                if params['ACTION']=='STATUS':callback({'RESULT':'OK','DATA':'CALLSIGN=OK2IKT'})
                else:callback({'RESULT':'OK','COUNT':'1','LOGID':'2'})
            c2.post=again;p2.startup();a2.timer.stop();a2.tick()
            inserts=[request for request in sent if request['ACTION']=='INSERT']
            self.assertEqual(len(inserts),1);self.assertIn('TWO',inserts[0]['ADIF'])
    def test_modified_log_prevents_automatic_resume(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);vault=MemoryVault();state={'source':'test.adi','rows':[qso('OLD')]}
            c,l,a,s,p=self.setup_session(folder,vault,state);c.configure('private-key');c.verified=True;a.enable('OK2IKT');a.timer.stop();p.shutdown()
            state['rows']=[qso('DIFFERENT')]
            c2,l2,a2,s2,p2=self.setup_session(folder,vault,state);requests=[]
            def post(params,callback,failed):requests.append(params);callback({'RESULT':'OK','DATA':'CALLSIGN=OK2IKT'})
            c2.post=post;p2.startup();a2.timer.stop()
            self.assertFalse(a2.enabled);self.assertEqual([request['ACTION'] for request in requests],['STATUS'])
