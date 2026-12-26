import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox
from qrz import QrzClient, QrzDialog
from qrz_upload import QrzUploader
from qrz_enrichment import UploadEnrichment
from qrz_credentials import CredentialStore, XmlCredentialStore
from qrz_xml_preferences import XmlPreferences
from test_qrz_resume import MemoryVault


class XmlPreferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def session(self, folder, vault):
        c=QrzClient(folder/'cache.json')
        settings=QSettings(str(folder/'settings.ini'),QSettings.Format.IniFormat)
        preferences=XmlPreferences(c,settings,XmlCredentialStore(vault))
        return c,settings,preferences

    def test_secure_roundtrip_and_restart_resumes_pending_enrichment(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);vault=MemoryVault();c,settings,p=self.session(folder,vault)
            settings.setValue('qrz/username','legacy-username')
            p.configure(' xml-user ','xml-private-password')
            self.assertTrue(settings.value('qrz/has_saved_xml_login',False,type=bool))
            self.assertFalse(settings.contains('qrz/username'))
            settings.setValue('qrz/pending_profile_refresh',json.dumps(['TEST1']));settings.sync()
            for path in folder.iterdir():
                self.assertNotIn('xml-private-password',path.read_text());self.assertNotIn('xml-user',path.read_text())
            c2,settings2,p2=self.session(folder,vault);u=QrzUploader();enrichment=UploadEnrichment(c2,u,settings2);requests=[]
            def post(params,callback):
                requests.append(params)
                if 'username' in params:callback({'Session':{'Key':'xml-session'}})
                else:callback({'Session':{'Key':'xml-session'},'Callsign':{'call':'TEST1','fname':'Alice','grid':'JO70CD12','geoloc':'grid'}})
            c2.post=post;p2.startup();self.app.processEvents()
            c2.timer.stop();c2.next_call();c2.timer.stop();c2.next_call()
            self.assertEqual((c2.username,c2.password),('xml-user','xml-private-password'))
            self.assertFalse(enrichment.pending);self.assertEqual(c2.positions['TEST1']['name'],'Alice')
            self.assertEqual(c2.positions['TEST1']['grid'],'JO70CD12')
            self.assertEqual(sum('username' in params for params in requests),1)
            self.assertEqual(sum('callsign' in params for params in requests),1)
            for path in folder.iterdir():self.assertNotIn('xml-private-password',path.read_text());self.assertNotIn('xml-session',path.read_text())

    def test_xml_and_api_keys_are_separate_and_forgetting_is_scoped(self):
        with tempfile.TemporaryDirectory() as d:
            vault=MemoryVault();api=CredentialStore(vault);api.save('logbook-private-key')
            c,settings,p=self.session(Path(d),vault);p.configure('xml-user','xml-password')
            self.assertEqual(len(vault.items),2)
            p.set_remember(False)
            self.assertEqual(api.load(),'logbook-private-key');self.assertIsNone(p.store.load())
            self.assertEqual(c.password,'xml-password')  # current session remains usable
            self.assertFalse(settings.value('qrz/has_saved_xml_login',True,type=bool))
            c2,_,p2=self.session(Path(d),vault);p2.startup();self.assertEqual(c2.password,'')
            p.set_remember(True);self.assertEqual(p.store.load(),('xml-user','xml-password'))
            api.delete();self.assertEqual(p.store.load(),('xml-user','xml-password'))

    def test_locked_vault_never_leaks_secret_or_enables_saved_flag(self):
        class Locked(MemoryVault):
            def set_password(self,*args):raise RuntimeError('backend error contains xml-secret')
            def get_password(self,*args):raise RuntimeError('backend error contains xml-secret')
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);c,settings,p=self.session(folder,Locked())
            with self.assertRaises(RuntimeError) as error:p.configure('user','xml-secret')
            self.assertNotIn('xml-secret',str(error.exception))
            self.assertFalse(settings.value('qrz/has_saved_xml_login',False,type=bool))
            settings.setValue('qrz/has_saved_xml_login',True);c.credentials('','');p.startup()
            self.assertEqual(c.password,'');self.assertIn('Unlock',p.message);self.assertNotIn('xml-secret',p.message)
            settings.sync()
            for path in folder.iterdir():self.assertNotIn('xml-secret',path.read_text())

    def test_corrupt_secret_and_failed_delete_are_handled(self):
        with tempfile.TemporaryDirectory() as d:
            vault=MemoryVault();c,settings,p=self.session(Path(d),vault)
            vault.set_password(p.store.service,p.store.account,'broken-secret-data')
            settings.setValue('qrz/has_saved_xml_login',True);p.startup()
            self.assertNotIn('broken-secret-data',p.message);self.assertEqual(c.password,'')
            p.configure('user','password')
            def fail(*args):raise RuntimeError('failed delete contains password')
            vault.delete_password=fail
            with self.assertRaises(RuntimeError) as error:p.set_remember(False)
            self.assertNotIn('contains password',str(error.exception));self.assertTrue(p.remember)
            self.assertTrue(settings.value('qrz/has_saved_xml_login',False,type=bool))

    def test_update_login_replaces_single_secret_and_session_only_opt_out(self):
        with tempfile.TemporaryDirectory() as d:
            vault=MemoryVault();c,settings,p=self.session(Path(d),vault)
            p.configure('first','first-password');p.configure('second','second-password')
            self.assertEqual(len(vault.items),1);self.assertEqual(p.store.load(),('second','second-password'))
            p.set_remember(False);p.configure('temporary','temporary-password');self.assertFalse(vault.items)
            settings.sync();self.assertNotIn('temporary-password',Path(d,'settings.ini').read_text())

    def test_dialog_close_saves_and_cancel_can_exit_after_store_failure(self):
        with tempfile.TemporaryDirectory() as d:
            vault=MemoryVault();c,settings,p=self.session(Path(d),vault)
            dialog=QrzDialog(None,c,settings,lambda selected:[],preferences=p)
            dialog.username.setText('xml-user');dialog.password.setText('xml-password');dialog.accept()
            self.assertEqual(dialog.result(),1);self.assertEqual(p.store.load(),('xml-user','xml-password'))
            def fail(*args):raise RuntimeError('locked')
            vault.set_password=fail
            dialog=QrzDialog(None,c,settings,lambda selected:[],preferences=p);dialog.show();dialog.password.setText('updated-password')
            with patch.object(QMessageBox,'warning') as warning:dialog.accept()
            self.assertTrue(dialog.isVisible());self.assertEqual(warning.call_count,1)
            self.assertEqual(c.password,'xml-password')
            dialog.reject();self.assertFalse(dialog.isVisible())

    def test_startup_denial_is_not_retried_when_opening_settings(self):
        with tempfile.TemporaryDirectory() as d:
            c,settings,p=self.session(Path(d),MemoryVault());settings.setValue('qrz/has_saved_xml_login',True)
            with patch.object(p.store,'load',side_effect=RuntimeError('Locked')) as load:
                p.startup();p.startup();self.assertEqual(load.call_count,1)
