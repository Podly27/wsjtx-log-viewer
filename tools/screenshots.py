"""Render privacy-safe README screenshots with an empty disposable log.
Run from the repository root: python tools/screenshots.py
No user settings or real station logs are read.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication
from app import Window
from detailmap import world_point


def main():
    app = QApplication([])
    app.setApplicationName('WSJTX-Log-Viewer-Screenshots')
    app.setStyle('Fusion')
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        os.environ['WSJTX_VIEWER_DRAFT_DIR'] = str(folder / 'drafts')
        os.environ['WSJTX_VIEWER_CACHE_DIR'] = str(folder / 'cache')
        os.environ['WSJTX_VIEWER_QRZ_DIR'] = str(folder / 'qrz')
        log = folder / 'wsjtx_log.adi'
        log.write_text('<ADIF_VER:5>3.1.0 <EOH>\n', encoding='ascii')
        settings = QSettings(str(folder / 'settings.ini'), QSettings.Format.IniFormat)
        settings.setValue('path', str(log))
        window = Window(settings)
        window.timer.stop(); window.logger_timer.stop()
        window.resize(1440, 960)
        window.path_label.setText('LIVE LOG  ·  wsjtx_log.adi')
        window.status.setText('Live monitoring · all dates in UTC')
        window.map.level = 5
        window.map.center = world_point(12, 49, window.map.size_world())
        window.show()
        output = Path(__file__).resolve().parents[1] / 'docs' / 'images'
        output.mkdir(parents=True, exist_ok=True)
        elapsed = [0]

        def capture_when_ready():
            elapsed[0] += 1
            if window.map.pending or not window.map.tiles:
                if elapsed[0] < 30:
                    QTimer.singleShot(1000, capture_when_ready)
                    return
                print('Map tiles failed to load; no screenshots saved.', flush=True)
                app.exit(1)
                return
            for theme in ('Light', 'Dark'):
                window.theme.setCurrentText(theme)
                app.processEvents()
                window.grab().save(str(output / ('screenshot-' + theme.lower() + '.png')))
            window.close()
            app.quit()

        QTimer.singleShot(1000, capture_when_ready)
        return app.exec()


if __name__ == '__main__':
    sys.exit(main())
