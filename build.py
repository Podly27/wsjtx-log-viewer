"""Run on each target OS: python build.py"""
import os
import subprocess
import sys
from pathlib import Path
os.chdir(Path(__file__).parent)
subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed',
                '--name', 'WSJTX-Log-Viewer', '--collect-submodules', 'keyring.backends', '--copy-metadata', 'keyring', '--icon',
                'assets/app.icns' if sys.platform == 'darwin' else ('assets/app.ico' if sys.platform == 'win32' else 'assets/icon.png'), '--add-data', 'assets' + os.pathsep + 'assets',
                'app.py'], check=True)
