"""Run on each target OS: python build.py"""
import os
import subprocess
import sys
from pathlib import Path
os.chdir(Path(__file__).parent)
subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed',
                '--name', 'WSJTX-Log-Viewer', '--add-data', 'assets' + os.pathsep + 'assets',
                'app.py'], check=True)
