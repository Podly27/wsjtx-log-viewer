import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import QApplication, Window
from core import export_adi
from test_core import record

class GuiTests(unittest.TestCase):
    def test_live_reload_preserves_filters_and_map(self):
        app = QApplication.instance() or QApplication([])
        window = Window(); window.timer.stop()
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
        window.settings.remove('path'); window.close()

if __name__ == '__main__': unittest.main()
