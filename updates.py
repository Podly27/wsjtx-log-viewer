"""GitHub release checks and verified, opt-in portable-app updates."""
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox

VERSION = '0.2.3'
REPOSITORY = 'Podly27/wsjtx-log-viewer'
API = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'


def version_tuple(text):
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', text)
    if not match:
        raise ValueError('Unsupported release version.')
    return tuple(map(int, match.groups()))


def asset_name(system=None, machine=None):
    system = system or sys.platform
    machine = (machine or platform.machine()).lower()
    if system == 'darwin':
        target = 'macos-arm64' if machine in ('arm64', 'aarch64') else 'macos-x64' if machine in ('x86_64', 'amd64') else None
    elif system in ('win32', 'linux') and machine in ('x86_64', 'amd64'):
        target = 'windows-x64' if system == 'win32' else 'linux-x64'
    else:
        target = None
    if not target:
        raise ValueError('No automatic update package is available for this platform.')
    return 'WSJTX-Log-Viewer-' + target + ('.tar.gz' if system == 'linux' else '.zip')


def select_release(data):
    if data.get('draft') or data.get('prerelease') or version_tuple(data['tag_name']) <= version_tuple(VERSION):
        return None
    name = asset_name()
    asset = next((a for a in data.get('assets', []) if a['name'] == name), None)
    if not asset:
        raise ValueError('This release has no package for this platform yet.')
    url = asset['browser_download_url']
    if not url.startswith(f'https://github.com/{REPOSITORY}/releases/download/'):
        raise ValueError('Unexpected update download location.')
    digest = asset.get('digest', '')
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
        raise ValueError('The release package has no SHA-256 integrity information.')
    return data['tag_name'], url, digest.split(':')[1], name


def validate_member(name, link=None):
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name:
        raise ValueError('Unsafe archive path.')
    if link:
        target = PurePosixPath(link)
        if target.is_absolute() or '\\' in link or ':' in link:
            raise ValueError('Unsafe archive link.')
        depth = len(path.parent.parts)
        for part in target.parts:
            depth += -1 if part == '..' else 0 if part == '.' else 1
            if depth < 1:
                raise ValueError('Archive link escapes the application.')


def extract_package(archive, destination):
    if str(archive).endswith('.zip'):
        with zipfile.ZipFile(archive) as source:
            for info in source.infolist():
                is_link = stat.S_ISLNK(info.external_attr >> 16)
                validate_member(info.filename, source.read(info).decode() if is_link else None)
            if sys.platform == 'darwin':
                subprocess.run(['/usr/bin/ditto', '-x', '-k', str(archive), str(destination)], check=True)
            else:
                if any(stat.S_ISLNK(i.external_attr >> 16) for i in source.infolist()):
                    raise ValueError('Unexpected symbolic link in Windows package.')
                source.extractall(destination)
    else:
        with tarfile.open(archive) as source:
            members = source.getmembers()
            for info in members:
                validate_member(info.name, info.linkname if info.issym() else None)
                if not (info.isfile() or info.isdir() or info.issym()):
                    raise ValueError('Unexpected special file in update package.')
            source.extractall(destination)


def installation_path():
    if not getattr(sys, 'frozen', False):
        raise ValueError('Automatic installation is available in packaged applications. Download the release when running from source.')
    exe = Path(sys.executable).resolve()
    if sys.platform == 'darwin':
        app = next((p for p in exe.parents if p.suffix == '.app'), None)
        if app is None:
            raise ValueError('Cannot locate the installed app bundle.')
        return app
    return exe.parent


def prepare_install(archive):
    target = installation_path()
    stage = Path(tempfile.mkdtemp(prefix='.wsjtx-update-', dir=str(target.parent)))
    try:
        extract_package(archive, stage)
        package = stage / ('WSJTX-Log-Viewer.app' if sys.platform == 'darwin' else 'WSJTX-Log-Viewer')
        executable = package / ('Contents/MacOS/WSJTX-Log-Viewer' if sys.platform == 'darwin' else 'WSJTX-Log-Viewer.exe' if sys.platform == 'win32' else 'WSJTX-Log-Viewer')
        if not executable.is_file():
            raise ValueError('The update package is incomplete.')
        return stage, package, target
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def launch_installer(stage, package, target):
    backup = stage / 'previous-version'
    pid = os.getpid()
    if sys.platform == 'win32':
        quote = lambda p: "'" + str(p).replace("'", "''") + "'"
        script = stage / 'install.ps1'
        exe = target / 'WSJTX-Log-Viewer.exe'
        script.write_text(f'''$ErrorActionPreference = 'Stop'
Wait-Process -Id {pid} -ErrorAction SilentlyContinue
try {{
  Move-Item -LiteralPath {quote(target)} -Destination {quote(backup)}
  try {{ Move-Item -LiteralPath {quote(package)} -Destination {quote(target)} }}
  catch {{ Move-Item -LiteralPath {quote(backup)} -Destination {quote(target)}; throw }}
  Start-Process -FilePath {quote(exe)}
}} catch {{ Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show('Update installation failed. The previous version was preserved. ' + $_) }}
''', encoding='utf-8-sig')
        subprocess.Popen(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script)], creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        q = lambda p: shlex.quote(str(p))
        script = stage / 'install.sh'
        restart = f'/usr/bin/open {q(target)}' if sys.platform == 'darwin' else f'{q(target / "WSJTX-Log-Viewer")} >/dev/null 2>&1 &'
        script.write_text(f'''#!/bin/sh
while kill -0 {pid} 2>/dev/null; do sleep 1; done
if mv {q(target)} {q(backup)}; then
  if mv {q(package)} {q(target)}; then
    {restart}
  else
    mv {q(backup)} {q(target)}
    {restart}
  fi
fi
''')
        subprocess.Popen(['/bin/sh', str(script)], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Updates(QObject):
    def __init__(self, window, settings):
        super().__init__(window)
        self.window, self.settings = window, settings
        self.network = QNetworkAccessManager(self)
        self.busy = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.timer.start(6 * 60 * 60 * 1000)
        if os.environ.get('QT_QPA_PLATFORM') != 'offscreen':
            QTimer.singleShot(5000, self.check)

    def check(self, manual=False):
        if self.busy:
            return
        self.busy = True
        request = QNetworkRequest(QUrl(API))
        request.setRawHeader(b'Accept', b'application/vnd.github+json')
        request.setRawHeader(b'User-Agent', b'WSJTX-Log-Viewer')
        request.setTransferTimeout(20000)
        reply = self.network.get(request)
        reply.finished.connect(lambda: self.checked(reply, manual))

    def checked(self, reply, manual):
        self.busy = False
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                raise ValueError('GitHub could not be reached. Try again later.')
            release = select_release(json.loads(bytes(reply.readAll())))
            if release is None:
                if manual:
                    QMessageBox.information(self.window, 'Software update', f'You are using the latest version ({VERSION}).')
                return
            if not manual and self.settings.value('updates/remind_later', '') == release[0]:
                return
            answer = QMessageBox.question(self.window, 'Update available',
                f'WSJT-X Log Viewer {release[0]} is available (installed: {VERSION}).\n\nDownload and install it now? The app will close and restart. Your log and settings are kept.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer == QMessageBox.StandardButton.Yes:
                self.download(release)
            else:
                self.settings.setValue('updates/remind_later', release[0])
        except (ValueError, KeyError, TypeError) as error:
            if manual:
                QMessageBox.warning(self.window, 'Update check failed', str(error))
        finally:
            reply.deleteLater()

    def download(self, release):
        self.busy = True
        self.temp = tempfile.TemporaryDirectory(prefix='wsjtx-download-')
        self.archive = Path(self.temp.name) / release[3]
        self.stream = self.archive.open('wb')
        self.digest = hashlib.sha256()
        self.download_error = None
        self.window.status.setText('Downloading update…')
        request = QNetworkRequest(QUrl(release[1]))
        request.setTransferTimeout(60000)
        reply = self.network.get(request)
        def consume():
            data = bytes(reply.readAll())
            try:
                self.stream.write(data)
                self.digest.update(data)
            except OSError as error:
                self.download_error = str(error)
                reply.abort()
        reply.readyRead.connect(consume)
        reply.downloadProgress.connect(lambda received, total: self.window.status.setText(f'Downloading update… {received // 1048576} MB' + (f' / {total // 1048576} MB' if total > 0 else '')))
        def finish():
            stage = None
            try:
                consume()
                self.stream.close()
                if self.download_error or reply.error() != QNetworkReply.NetworkError.NoError:
                    raise ValueError(self.download_error or 'Download failed. Please try again.')
                if self.digest.hexdigest() != release[2]:
                    raise ValueError('The downloaded package failed its SHA-256 integrity check.')
                stage, package, target = prepare_install(self.archive)
                if QMessageBox.question(self.window, 'Install update',
                    'The update is verified and ready. Close this app and install now? The previous version will be kept beside the application until you remove it.',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes) != QMessageBox.StandardButton.Yes:
                    shutil.rmtree(stage, ignore_errors=True)
                    return
                # closeEvent resolves temporary edits and waits for active QRZ requests.
                if self.window.qrz_uploader.busy:
                    raise ValueError('A QRZ request is running. Wait for it to finish, then check for updates again.')
                app = QApplication.instance()
                quit_on_close = app.quitOnLastWindowClosed()
                app.setQuitOnLastWindowClosed(False)
                if not self.window.close():
                    app.setQuitOnLastWindowClosed(quit_on_close)
                    shutil.rmtree(stage, ignore_errors=True)
                    return
                launch_installer(stage, package, target)
                app.quit()
            except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile, tarfile.TarError) as error:
                if stage:
                    shutil.rmtree(stage, ignore_errors=True)
                QApplication.instance().setQuitOnLastWindowClosed(True)
                self.window.show()
                QMessageBox.warning(self.window, 'Update not installed', str(error) + '\n\nYou can also download the release from GitHub.')
                QDesktopServices.openUrl(QUrl(f'https://github.com/{REPOSITORY}/releases/latest'))
            finally:
                self.busy = False
                self.temp.cleanup()
                reply.deleteLater()
                self.window.status.setText('Update check completed')
        reply.finished.connect(finish)
