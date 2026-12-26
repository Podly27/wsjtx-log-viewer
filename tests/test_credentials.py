import json
import sys
import unittest
from unittest.mock import patch
from qrz_credentials import (SharedVault,CredentialStore,XmlCredentialStore,system_backend,
                             SERVICE,ACCOUNT,XML_SERVICE,XML_ACCOUNT,VAULT_SERVICE,VAULT_ACCOUNT)


class Vault:
    def __init__(self):self.items={};self.reads=[];self.writes=0
    def get_password(self,service,account):
        self.reads.append((service,account));return self.items.get((service,account))
    def set_password(self,service,account,password):self.writes+=1;self.items[(service,account)]=password
    def delete_password(self,service,account):self.items.pop((service,account),None)


class CredentialTests(unittest.TestCase):
    def test_existing_bundle_is_read_once_for_both_logins_and_unchanged_saves(self):
        backend=Vault();backend.items[(VAULT_SERVICE,VAULT_ACCOUNT)]=json.dumps({
            'version':1,'values':{'api_key':'api-secret','xml_login':json.dumps({'username':'user','password':'xml-secret'})}})
        with patch('qrz_credentials._shared_vault',SharedVault(backend)):
            api=CredentialStore();xml=XmlCredentialStore()
            self.assertEqual(api.load(),'api-secret');self.assertEqual(xml.load(),('user','xml-secret'))
            self.assertEqual(api.load(),'api-secret');api.save('api-secret');xml.save('user','xml-secret')
            self.assertEqual(backend.reads,[(VAULT_SERVICE,VAULT_ACCOUNT)]);self.assertEqual(backend.writes,0)
            api.save('updated');self.assertEqual(xml.load(),('user','xml-secret'));self.assertEqual(backend.writes,1)

    def test_legacy_migration_retains_recoverable_originals_and_forget_is_scoped(self):
        backend=Vault();backend.items[(SERVICE,ACCOUNT)]='api-secret'
        backend.items[(XML_SERVICE,XML_ACCOUNT)]=json.dumps({'username':'user','password':'xml-secret'})
        vault=SharedVault(backend);api=CredentialStore(vault);xml=XmlCredentialStore(vault)
        self.assertEqual(api.load(),'api-secret');self.assertEqual(xml.load(),('user','xml-secret'))
        self.assertEqual(len(backend.reads),3);self.assertEqual(backend.writes,1)
        self.assertIn((SERVICE,ACCOUNT),backend.items);self.assertIn((XML_SERVICE,XML_ACCOUNT),backend.items)
        xml.delete();self.assertNotIn((XML_SERVICE,XML_ACCOUNT),backend.items)
        restarted=SharedVault(backend)
        self.assertIsNone(XmlCredentialStore(restarted).load());self.assertEqual(CredentialStore(restarted).load(),'api-secret')
        CredentialStore(restarted).delete();self.assertNotIn((SERVICE,ACCOUNT),backend.items)
        self.assertEqual(CredentialStore(SharedVault(backend)).load(),'')

    def test_denial_never_reprompts_or_overwrites_existing_secrets(self):
        class Locked(Vault):
            def get_password(self,*args):self.reads.append(args);raise RuntimeError('private-backend-value')
        backend=Locked();vault=SharedVault(backend)
        for store in (CredentialStore(vault),XmlCredentialStore(vault),CredentialStore(vault)):
            with self.assertRaises(RuntimeError) as error:store.load()
            self.assertNotIn('private-backend-value',str(error.exception))
        self.assertEqual(len(backend.reads),1);self.assertEqual(backend.writes,0)

    def test_failed_or_corrupt_migration_never_discards_old_credentials(self):
        backend=Vault();backend.items[(SERVICE,ACCOUNT)]='api-secret'
        def fail(*args):raise RuntimeError('write failed')
        backend.set_password=fail
        with self.assertRaises(RuntimeError):CredentialStore(SharedVault(backend)).load()
        self.assertEqual(backend.items[(SERVICE,ACCOUNT)],'api-secret')
        backend.items[(VAULT_SERVICE,VAULT_ACCOUNT)]='broken-secret'
        with self.assertRaises(RuntimeError) as error:CredentialStore(SharedVault(backend)).load()
        self.assertNotIn('broken-secret',str(error.exception))

    @unittest.skipUnless(sys.platform=='darwin','macOS Security framework')
    def test_mac_updates_preserve_existing_item_and_never_delete_it(self):
        from keyring.backends.macOS import Keyring,api
        with patch.object(api._sec,'SecItemUpdate',return_value=0) as update,patch.object(Keyring,'set_password') as fallback:
            system_backend().set_password('test-service','test-account','dummy-value')
            self.assertEqual(update.call_count,1);fallback.assert_not_called()
        with patch.object(api._sec,'SecItemUpdate',return_value=api.error.item_not_found),patch.object(Keyring,'set_password') as fallback:
            system_backend().set_password('test-service','test-account','dummy-value')
            fallback.assert_called_once()
        with patch.object(api._sec,'SecItemUpdate',return_value=api.error.keychain_denied),patch.object(Keyring,'set_password') as fallback:
            with self.assertRaises(Exception):system_backend().set_password('test-service','test-account','dummy-value')
            fallback.assert_not_called()
