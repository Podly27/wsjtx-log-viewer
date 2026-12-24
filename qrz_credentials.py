"""OS-protected QRZ credentials. No automatic third-party/plaintext fallback."""
import sys

SERVICE='WSJTX-Log-Viewer/QRZ Logbook'
ACCOUNT='active-api-key'


class CredentialStore:
    def __init__(self,backend=None):self._backend=backend
    def backend(self):
        if self._backend is None:
            if sys.platform=='darwin':
                from keyring.backends.macOS import Keyring
                self._backend=Keyring()
            elif sys.platform=='win32':
                from keyring.backends.Windows import WinVaultKeyring
                self._backend=WinVaultKeyring()
            elif sys.platform.startswith('linux'):
                from keyring.backends.SecretService import Keyring
                self._backend=Keyring()
            else:raise RuntimeError('No supported system credential store is available.')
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
    service = 'WSJTX-Log-Viewer/QRZ XML'
    account = 'active-login'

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
