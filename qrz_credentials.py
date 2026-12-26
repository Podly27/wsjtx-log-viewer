"""OS-protected QRZ credentials. No automatic third-party/plaintext fallback."""
import sys
import json

SERVICE='WSJTX-Log-Viewer/QRZ Logbook'
ACCOUNT='active-api-key'
XML_SERVICE='WSJTX-Log-Viewer/QRZ XML'
XML_ACCOUNT='active-login'
VAULT_SERVICE='WSJTX-Log-Viewer/QRZ'
VAULT_ACCOUNT='credentials'


def system_backend():
    if sys.platform=='darwin':
        from keyring.backends.macOS import Keyring, api
        import ctypes
        class UpdatingKeyring(Keyring):
            def set_password(self,service,username,password):
                # keyring's macOS writer deletes/recreates items, losing their ACL.
                # Update the secret in place so the user's access decision survives.
                update=api._sec.SecItemUpdate
                update.argtypes=(ctypes.c_void_p,ctypes.c_void_p);update.restype=api.OS_status
                query=api.create_query(kSecClass=api.k_('kSecClassGenericPassword'),kSecAttrService=service,kSecAttrAccount=username)
                create_data=api._found.CFDataCreate
                create_data.argtypes=(ctypes.c_void_p,ctypes.c_void_p,ctypes.c_long);create_data.restype=ctypes.c_void_p
                encoded=password.encode('utf-8');buffer=ctypes.create_string_buffer(encoded)
                data=create_data(None,buffer,len(encoded))
                changes=api.create_query(kSecValueData=ctypes.c_void_p(data))
                release=api._found.CFRelease;release.argtypes=(ctypes.c_void_p,);release.restype=None
                try:status=update(query,changes)
                finally:release(query);release(changes);release(data)
                if status==api.error.item_not_found:super().set_password(service,username,password)
                else:api.Error.raise_for_status(status)
        return UpdatingKeyring()
    if sys.platform=='win32':
        from keyring.backends.Windows import WinVaultKeyring
        return WinVaultKeyring()
    if sys.platform.startswith('linux'):
        from keyring.backends.SecretService import Keyring
        return Keyring()
    raise RuntimeError('No supported system credential store is available.')


class SharedVault:
    """One protected item and one read per process, with legacy migration."""
    fields={(SERVICE,ACCOUNT):'api_key',(XML_SERVICE,XML_ACCOUNT):'xml_login'}
    def __init__(self,backend=None):
        self.backend=backend;self.values=None;self.failed=False
    def read(self):
        if self.failed:raise RuntimeError('Credential access failed earlier in this session.')
        if self.values is not None:return
        try:
            if self.backend is None:self.backend=system_backend()
            raw=self.backend.get_password(VAULT_SERVICE,VAULT_ACCOUNT)
            if raw is not None:
                data=json.loads(raw)
                if not isinstance(data,dict) or data.get('version')!=1 or not isinstance(data.get('values'),dict):raise ValueError('Invalid vault')
                values=data['values']
                if any(k not in self.fields.values() or not isinstance(v,str) for k,v in values.items()):raise ValueError('Invalid vault')
            else:
                values={}
                for (service,account),field in self.fields.items():
                    value=self.backend.get_password(service,account)
                    if value is not None:values[field]=value
                # Retain legacy entries until explicitly forgotten; never risk
                # deleting the only copy during a migration or denied access.
                if values:self.write(values)
            self.values=values
        except Exception:
            self.failed=True
            raise RuntimeError('The system credential store could not be opened.') from None
    def write(self,values):
        self.backend.set_password(VAULT_SERVICE,VAULT_ACCOUNT,json.dumps({'version':1,'values':values}))
    def get_password(self,service,account):
        self.read();return self.values.get(self.fields[(service,account)])
    def set_password(self,service,account,password):
        self.read();values=dict(self.values);values[self.fields[(service,account)]]=password
        if values!=self.values:self.write(values);self.values=values
    def delete_password(self,service,account):
        self.read()
        if self.backend.get_password(service,account) is not None:self.backend.delete_password(service,account)
        values=dict(self.values);values.pop(self.fields[(service,account)],None)
        # Keep an empty versioned item: old entries must never be resurrected.
        self.write(values);self.values=values


_shared_vault=None
def shared_vault():
    global _shared_vault
    if _shared_vault is None:_shared_vault=SharedVault()
    return _shared_vault


class CredentialStore:
    def __init__(self,backend=None):self._backend=backend
    def backend(self):
        if self._backend is None:
            self._backend=shared_vault()
        return self._backend
    def load(self):
        try:return self.backend().get_password(SERVICE,ACCOUNT) or ''
        except Exception:raise RuntimeError('The system credential store is unavailable or locked. Unlock it, then reopen QRZ upload settings.') from None
    def save(self,key):
        if not key:raise ValueError('The API key is empty.')
        try:self.backend().set_password(SERVICE,ACCOUNT,key)
        except Exception:raise RuntimeError('The system credential store could not save the API key. No plaintext fallback was used.') from None
    def delete(self):
        try:
            backend=self.backend()
            if backend.get_password(SERVICE,ACCOUNT) is not None:backend.delete_password(SERVICE,ACCOUNT)
        except Exception:raise RuntimeError('The saved API key could not be removed from the system credential store.') from None


class XmlCredentialStore(CredentialStore):
    """Keep the XML username and password together, separate from the API key."""
    service = XML_SERVICE
    account = XML_ACCOUNT

    def load(self):
        import json
        try:
            raw = self.backend().get_password(self.service, self.account)
            if not raw: return None
            login = json.loads(raw)
            if not isinstance(login, dict) or not all(isinstance(login.get(k), str) and login[k] for k in ('username', 'password')):
                raise ValueError('Invalid saved login')
            return login['username'], login['password']
        except Exception:
            raise RuntimeError('The saved XML login could not be read. Unlock the system credential store, then reopen QRZ.com settings.') from None

    def save(self, username, password):
        import json
        if not username or not password: raise ValueError('Enter both the XML username and password.')
        try:
            self.backend().set_password(self.service, self.account, json.dumps({'username':username, 'password':password}))
        except Exception:
            raise RuntimeError('The system credential store could not save the XML login. No plaintext fallback was used.') from None

    def delete(self):
        try:
            backend = self.backend()
            if backend.get_password(self.service, self.account) is not None:
                backend.delete_password(self.service, self.account)
        except Exception:
            raise RuntimeError('The saved XML login could not be removed from the system credential store.') from None
