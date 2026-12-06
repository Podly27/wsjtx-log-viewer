import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import QApplication, Window
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QPalette
from themes import effective_theme
from core import export_adi
from test_core import record

class GuiTests(unittest.TestCase):
    def test_live_reload_preserves_filters_and_map(self):
        app = QApplication.instance() or QApplication([])
        settings_dir = tempfile.TemporaryDirectory(); self.addCleanup(settings_dir.cleanup)
        settings = QSettings(str(Path(settings_dir.name)/'settings.ini'), QSettings.Format.IniFormat)
        window = Window(settings); window.timer.stop()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'wsjtx_log.adi'; p.write_text(export_adi([record()]))
            window.watch(str(p)); window.band.setCurrentText('20m')
            window.map_toggle.setChecked(True)
            p.write_text(export_adi([record(),record(band='40m'),record(call='K1ABC')]))
            window.poll()
            self.assertEqual(window.band.currentText(),'20m')
            self.assertEqual(window.model.rowCount(),2)
            self.assertEqual(len(window.map.points),2)
            window.show(); app.processEvents()
            screenshot = os.environ.get('VIEWER_SCREENSHOT')
            if screenshot: window.grab().save(screenshot)
            window.map_toggle.setChecked(False)
            self.assertTrue(window.map.isHidden())
        window.close()

    def test_theme_switching_contrast_system_and_persistence(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            settings = QSettings(str(Path(d)/'settings.ini'), QSettings.Format.IniFormat)
            window = Window(settings); window.timer.stop(); window.show()
            for mode in ('Light', 'Dark', 'System'):
                window.theme.setCurrentText(mode); app.processEvents()
                palette = app.palette()
                fg = palette.color(QPalette.ColorRole.Text)
                bg = palette.color(QPalette.ColorRole.Base)
                def luminance(color):
                    rgb = [color.redF(), color.greenF(), color.blueF()]
                    linear = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in rgb]
                    return sum(v*w for v,w in zip(linear, [.2126,.7152,.0722]))
                lo, hi = sorted([luminance(fg), luminance(bg)])
                self.assertGreater((hi+.05)/(lo+.05), 7)
                self.assertEqual(settings.value('theme'), mode)
                if os.environ.get('THEME_PREVIEWS'):
                    window.grab().save(str(Path(os.environ['THEME_PREVIEWS'])/('viewer-'+mode.lower()+'.png')))
            self.assertEqual(effective_theme('System', Qt.ColorScheme.Dark), 'Dark')
            self.assertEqual(effective_theme('System', Qt.ColorScheme.Light), 'Light')
            self.assertEqual(effective_theme('Light', Qt.ColorScheme.Dark), 'Light')
            window.theme.setCurrentText('Dark'); window.close()
            reopened = Window(settings); reopened.timer.stop()
            self.assertEqual(reopened.theme.currentText(), 'Dark')
            reopened.close()

if __name__ == '__main__': unittest.main()
