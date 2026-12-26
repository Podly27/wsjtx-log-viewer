import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import sys
import tempfile
import unittest
_cache = tempfile.TemporaryDirectory()
os.environ['WSJTX_VIEWER_CACHE_DIR'] = _cache.name
os.environ['WSJTX_VIEWER_DRAFT_DIR'] = os.path.join(_cache.name,'drafts')
os.environ['WSJTX_VIEWER_QRZ_DIR'] = os.path.join(_cache.name,'qrz')
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import QApplication, Window, Map
from PySide6.QtCore import QSettings, Qt, QPointF
from PySide6.QtGui import QPalette
from themes import effective_theme
from core import export_adi
from test_core import record

class GuiTests(unittest.TestCase):
    def test_window_geometry_and_splitter_survive_restart_with_hidden_map(self):
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'settings.ini';settings=QSettings(str(path),QSettings.Format.IniFormat)
            settings.setValue('path',str(Path(d)/'missing.adi'))
            def window():
                w=Window(QSettings(str(path),QSettings.Format.IniFormat));w.timer.stop();w.logger_timer.stop();w.map.source.setCurrentText('Offline');w.show();app.processEvents();return w
            w=window();w.resize(760,700);w.move(10,40);app.processEvents()
            w.splitter.setSizes([170,370]);app.processEvents()
            expected_size=w.size();expected_position=w.pos();sizes=w.splitter.sizes();ratio=sizes[0]/sum(sizes)
            w.close();app.processEvents()
            restored=window()
            self.assertEqual(restored.size(),expected_size)
            self.assertLessEqual((restored.pos()-expected_position).manhattanLength(),4)
            sizes=restored.splitter.sizes();self.assertAlmostEqual(sizes[0]/sum(sizes),ratio,delta=.02)
            restored.map_toggle.setChecked(False);restored.close();app.processEvents()
            hidden=window();self.assertFalse(hidden.map_toggle.isChecked());self.assertTrue(hidden.map.isHidden())
            hidden.map_toggle.setChecked(True);app.processEvents()
            sizes=hidden.splitter.sizes();self.assertAlmostEqual(sizes[0]/sum(sizes),ratio,delta=.02);hidden.close()

    def test_invalid_or_offscreen_saved_window_geometry_is_recoverable(self):
        from PySide6.QtCore import QByteArray
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            settings=QSettings(str(Path(d)/'settings.ini'),QSettings.Format.IniFormat)
            settings.setValue('path',str(Path(d)/'missing.adi'));settings.setValue('window/geometry','broken');settings.setValue('window/splitter',QByteArray(b'broken'))
            w=Window(settings);w.timer.stop();w.logger_timer.stop();w.map.source.setCurrentText('Offline');w.show();app.processEvents()
            w.move(50000,50000);app.processEvents();w.close();app.processEvents()
            restored=Window(settings);restored.timer.stop();restored.logger_timer.stop();restored.map.source.setCurrentText('Offline');restored.show();app.processEvents()
            self.assertTrue(any(screen.availableGeometry().intersects(restored.frameGeometry()) for screen in app.screens()));restored.close()

    def test_filters_and_map_view_survive_restart_resize_reload_and_reset(self):
        import json
        from detailmap import world_point
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QMouseEvent
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'settings.ini';settings=QSettings(str(path),QSettings.Format.IniFormat)
            log=Path(d)/'log.adi';settings.setValue('path',str(log))
            w=Window(settings);w.timer.stop();w.logger_timer.stop();w.show();app.processEvents()
            w.period.setCurrentText('Last 7 days');w.band.addItem('40m');w.band.setCurrentText('40m');w.callsign_search.setText('ok2')
            w.map.source.setCurrentText('Offline');w.map.grid_toggle.setChecked(False)
            w.map.zoom_by(8);w.map.center=world_point(14.5,50.1,w.map.size_world())
            event=QMouseEvent(QEvent.Type.MouseButtonRelease,QPointF(100,100),QPointF(100,100),Qt.MouseButton.LeftButton,Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier)
            w.map.mouseReleaseEvent(event);level=w.map.level;centre=(w.map.center.x()/w.map.size_world(),w.map.center.y()/w.map.size_world());w.close()
            restored=Window(QSettings(str(path),QSettings.Format.IniFormat));restored.timer.stop();restored.logger_timer.stop();restored.resize(800,600);restored.show();app.processEvents()
            self.assertEqual(restored.period.currentText(),'Last 7 days');self.assertEqual(restored.band.currentText(),'40m');self.assertEqual(restored.callsign_search.text(),'ok2')
            self.assertEqual(restored.map.level,level);self.assertEqual(restored.map.source.currentText(),'Offline');self.assertFalse(restored.map.grid_toggle.isChecked())
            self.assertAlmostEqual(restored.map.center.x()/restored.map.size_world(),centre[0]);self.assertAlmostEqual(restored.map.center.y()/restored.map.size_world(),centre[1])
            log.write_text(export_adi([record(band='20m')]));restored.poll(force=True)
            self.assertEqual(restored.band.currentText(),'40m');self.assertEqual(restored.callsign_search.text(),'ok2')
            restored.map.reset_view();reset=json.loads(restored.settings.value('map/view'));self.assertEqual(reset['level'],restored.map.level);restored.close()
            reopened=Window(QSettings(str(path),QSettings.Format.IniFormat));reopened.timer.stop();reopened.logger_timer.stop()
            self.assertEqual(reopened.map.level,reset['level']);self.assertAlmostEqual(reopened.map.center.x()/reopened.map.size_world(),reset['x']);reopened.close()

    def test_invalid_saved_view_and_period_use_safe_defaults(self):
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            for state in ('broken','null','[]','{"level":99,"x":0.5,"y":0.5}','{"level":4,"x":"NaN","y":0.5}'):
                settings=QSettings(str(Path(d)/'settings.ini'),QSettings.Format.IniFormat)
                settings.setValue('path',str(Path(d)/'missing.adi'));settings.setValue('map/view',state);settings.setValue('filters/period','invalid')
                w=Window(settings);w.timer.stop();w.logger_timer.stop();self.assertEqual(w.period.currentText(),'All');self.assertEqual(w.map.level,2);w.close()

    def test_compact_controls_fit_and_wrap_without_overlapping_table(self):
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            settings=QSettings(str(Path(d)/'settings.ini'),QSettings.Format.IniFormat)
            settings.setValue('path',str(Path(d)/'missing.adi'))
            w=Window(settings);w.timer.stop();w.logger_timer.stop();w.map.source.setCurrentText('Offline');w.show()
            for mode in ('Light','Dark'):
                w.theme.setCurrentText(mode)
                for width in (1240,760):
                    w.resize(width,800);app.processEvents()
                    self.assertLess(w.toolbar.height(),120 if width==760 else 85)
                    self.assertLess(w.toolbar.geometry().bottom(),w.table.mapTo(w,w.table.rect().topLeft()).y())
                    controls=[w.period,w.band,w.callsign_search,w.map_toggle,w.live_toggle,w.live_only,w.live_button]
                    for control in controls:
                        self.assertTrue(control.isVisible());self.assertGreaterEqual(control.x(),0)
                        self.assertLessEqual(control.geometry().right(),control.parentWidget().width())
                    for i,control in enumerate(controls):
                        for other in controls[i+1:]:self.assertFalse(control.geometry().intersects(other.geometry()))
            self.assertFalse(w.edits_button.isVisible());self.assertFalse(w.path_label.isVisible())
            w.close()

    def test_live_reload_preserves_filters_and_map(self):
        app = QApplication.instance() or QApplication([])
        settings_dir = tempfile.TemporaryDirectory(); self.addCleanup(settings_dir.cleanup)
        settings = QSettings(str(Path(settings_dir.name)/'settings.ini'), QSettings.Format.IniFormat)
        window = Window(settings); window.timer.stop(); window.map.source.setCurrentText('Offline')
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
            window = Window(settings); window.timer.stop(); window.map.source.setCurrentText('Offline'); window.show()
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
            reopened = Window(settings); reopened.timer.stop(); reopened.map.source.setCurrentText('Offline')
            self.assertEqual(reopened.theme.currentText(), 'Dark')
            reopened.close()

    def test_map_proportions_zoom_anchor_and_reset(self):
        app = QApplication.instance() or QApplication([])
        map_widget = Map()
        for width, height in [(1200, 240), (600, 600), (800, 400)]:
            map_widget.resize(width, height)
            west, east = map_widget.project(-180, 0), map_widget.project(180, 0)
            north, south = map_widget.project(0, 90), map_widget.project(0, -90)
            self.assertAlmostEqual((east.x()-west.x())/(south.y()-north.y()), 2)
        map_widget.resize(800, 400)
        anchor = map_widget.project(45, 20)
        map_widget.zoom_by(2, anchor)
        self.assertAlmostEqual(map_widget.project(45, 20).x(), anchor.x())
        self.assertAlmostEqual(map_widget.project(45, 20).y(), anchor.y())
        map_widget.zoom_by(100); self.assertEqual(map_widget.zoom, 64)
        map_widget.offset = QPointF(100000, -100000); map_widget.clamp_offset()
        self.assertLess(map_widget.offset.x(), 100000)
        map_widget.reset_view(); self.assertEqual(map_widget.zoom, 1)
        self.assertEqual(map_widget.offset, QPointF(0, 0))
        map_widget.close()

    def test_resizing_and_four_character_grid(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            settings = QSettings(str(Path(d)/'settings.ini'), QSettings.Format.IniFormat)
            settings.setValue('path', str(Path(d)/'missing.adi'))
            window = Window(settings); window.timer.stop(); window.map.source.setCurrentText('Offline'); window.show(); app.processEvents()
            window.resize(800, 600); app.processEvents()
            self.assertEqual(window.width(), 800)
            self.assertEqual(window.height(), 600)
            self.assertTrue(window.size_grip.isVisible())
            window.map.resize(800,400); window.map.zoom_by(16)
            cells = window.map.visible_grid_cells()
            self.assertTrue(cells)
            self.assertTrue(all(len(label) == 4 for rect,label in cells))
            self.assertTrue(all(label[:2].isalpha() and label[2:].isdigit() for rect,label in cells))
            window.close()

    def test_detailed_map_projection_and_zoom_anchor(self):
        from detailmap import world_point, coordinates, detailed_map_class
        app = QApplication.instance() or QApplication([])
        widget = detailed_map_class(Map)(); widget.source.setCurrentText('Offline'); widget.resize(800,400)
        for lon,lat in [(15,50),(-73,40),(179,-80)]:
            x,y = coordinates(world_point(lon,lat,4096),4096)
            self.assertAlmostEqual(x,lon); self.assertAlmostEqual(y,lat)
        anchor = QPointF(550,250); location = widget.unproject(anchor)
        widget.zoom_by(2,anchor)
        projected = widget.project(*location)
        self.assertAlmostEqual(projected.x(),anchor.x()); self.assertAlmostEqual(projected.y(),anchor.y())
        widget.close()

    def test_temporary_editor_yellow_export_and_close_prompt(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        from core import parse_adi, value
        from editor import QsoEditor
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'wsjtx_log.adi';r=record();r['MODE']=('FT8','');path.write_text(export_adi([r]))
            snapshot=path.read_bytes()
            settings=QSettings(str(Path(d)/'settings.ini'),QSettings.Format.IniFormat);settings.setValue('path',str(path))
            w=Window(settings);w.timer.stop();w.logger_timer.stop();w.map.source.setCurrentText('Offline')
            editor=QsoEditor(w,r,lambda fields:w.drafts.stage(w.records,0,fields))
            editor.inputs['CALL'].setText('OK2IKT');editor.inputs['BAND'].setText('40m');editor.save();w.refresh()
            self.assertEqual(editor.result(),1);self.assertEqual(path.read_bytes(),snapshot)
            self.assertEqual(value(w.model.records[0],'CALL'),'OK2IKT')
            self.assertEqual(w.model.data(w.model.index(0,2),Qt.ItemDataRole.BackgroundRole).name(),'#fff0b3')
            self.assertIsNone(w.model.data(w.model.index(0,0),Qt.ItemDataRole.BackgroundRole))
            self.assertGreaterEqual(w.band.findText('40m'),0)
            self.assertEqual(value(parse_adi(export_adi(w.model.records))[0],'CALL'),'OK2IKT')
            w.logger_was_running=True
            with patch('app.logger_running',return_value=False),patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No) as question:
                w.check_logger();w.check_logger();self.assertEqual(question.call_count,1)
            self.assertTrue(w.drafts.entries);self.assertEqual(path.read_bytes(),snapshot)
            with patch('app.logger_running',return_value=False),patch('drafts.logger_running',return_value=False),patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
                self.assertTrue(w.offer_save())
            self.assertEqual(value(parse_adi(path.read_text())[0],'CALL'),'OK2IKT')
            self.assertIsNone(w.model.data(w.model.index(0,2),Qt.ItemDataRole.BackgroundRole))
            self.assertFalse(w.drafts.entries);w.close()

if __name__ == '__main__': unittest.main()
