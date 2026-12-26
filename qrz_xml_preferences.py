"""Remember XML login only in the system vault; restore pending lookups on startup."""
from PySide6.QtCore import QObject, Signal
from qrz_credentials import XmlCredentialStore


class XmlPreferences(QObject):
    notice = Signal(str)

    def __init__(self, client, settings, store=None, parent=None):
        super().__init__(parent)
        self.client, self.settings = client, settings
        self.store = store if store is not None else XmlCredentialStore()
        self.saved_login = None
        self.message = ''
        self.startup_attempted = False

    @property
    def remember(self):
        return self.settings.value('qrz/save_xml_login', True, type=bool)

    def report(self, text):
        self.message = text; self.notice.emit(text)

    def startup(self):
        if self.startup_attempted or self.client.password or not self.remember or not self.settings.value('qrz/has_saved_xml_login', False, type=bool):
            return
        self.startup_attempted = True
        try:
            login = self.store.load()
            if not login:
                self.settings.setValue('qrz/has_saved_xml_login', False); self.settings.sync()
                self.report('No saved XML login was found. Enter it once in QRZ.com settings.'); return
            self.saved_login = login
            self.client.credentials(*login)
            self.settings.remove('qrz/username'); self.settings.sync()
            self.report('XML login restored from the system credential store. Automatic profile refresh is ready.')
        except RuntimeError as error:
            self.report(str(error))

    def configure(self, username, password):
        username = username.strip()
        if self.remember and username and password:
            login = (username, password)
            if login != self.saved_login or not self.settings.value('qrz/has_saved_xml_login', False, type=bool):
                self.store.save(*login)
                self.saved_login = login
                self.settings.setValue('qrz/has_saved_xml_login', True)
            self.settings.remove('qrz/username'); self.settings.sync()
            self.report('XML login saved in the system credential store.')
        # Do not replace a working in-memory login if secure storage failed.
        self.client.credentials(username, password)

    def set_remember(self, enabled):
        previous = self.remember
        if not enabled:
            if self.settings.value('qrz/has_saved_xml_login', False, type=bool):
                self.store.delete()
            self.settings.setValue('qrz/has_saved_xml_login', False)
            self.saved_login = None
        self.settings.setValue('qrz/save_xml_login', enabled); self.settings.sync()
        if enabled:
            try:
                self.configure(self.client.username, self.client.password)
            except RuntimeError:
                self.settings.setValue('qrz/save_xml_login', previous); self.settings.sync()
                raise
        else:
            self.report('Saved XML login removed. The current login remains in memory until this app closes.')
