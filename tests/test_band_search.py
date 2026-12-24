import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QFileDialog
from bands import band_color, band_sort_key, BAND_COLORS
from core import filtered, export_adi, parse_adi, value
from test_core import record


class BandSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def test_partial_case_insensitive_search_combines_with_filters(self):
        rows=[record(call='OK2ABC'),record(call='DL/OK2ABC/P'),record(call='OK1ABC'),record(call='OK2XYZ',band='40m')]
        self.assertEqual(len(filtered(rows,callsign=' ok2 ')),3)
        self.assertEqual(len(filtered(rows,band='20m',callsign='OK2')),2)
        self.assertEqual([value(r,'CALL') for r in filtered(rows,callsign='/p')],['DL/OK2ABC/P'])
        self.assertFalse(filtered(rows,callsign='*'))
        self.assertEqual(len(filtered(rows,callsign='')),4)

    def test_band_colours_legend_and_overlapping_pie_markers(self):
        from app import Map
        from detailmap import detailed_map_class
        self.assertEqual(band_color(' 20M '),band_color('20m'))
        self.assertEqual(band_color('2200m'),band_color('2190m'))
        self.assertNotEqual(band_color('20m'),band_color('40m'))
        self.assertEqual(len(set(BAND_COLORS.values())),len(BAND_COLORS))
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'WSJTX_VIEWER_CACHE_DIR':d}):
            m=detailed_map_class(Map)();m.source.setCurrentText('Offline');m.grid_toggle.setChecked(False)
            m.resize(800,400);m.points=[record(band='20m'),record(call='SECOND',band='40m')]
            invalid=record(call='NO_LOCATION',band='6m');invalid['GRIDSQUARE']=('INVALID','');m.points.append(invalid)
            groups=m.marker_groups();self.assertEqual(len(groups),1)
            self.assertEqual(set(next(iter(groups.values()))),{'20m','40m'})
            self.assertEqual(m.band_legend(),[('40m',band_color('40m')),('20m',band_color('20m'))])
            m.show();self.app.processEvents();image=m.grab().toImage()
            point=m.project(15,50.5);x,y=round(point.x()),round(point.y())
            colours={image.pixelColor(a,b).name() for a in range(x-6,x+7) for b in range(y-6,y+7)}
            self.assertIn(band_color('20m'),colours);self.assertIn(band_color('40m'),colours)
            m.points=[m.points[0]];self.assertEqual(m.band_legend(),[('20m',band_color('20m'))]);m.close()

    def test_gui_search_live_reload_and_filtered_export(self):
        from app import Window
        today=datetime.now(timezone.utc).strftime('%Y%m%d')
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);log=p/'wsjtx_log.adi'
            rows=[record(today,call='OK2ABC'),record(today,call='DL/OK2ABC/P'),record(today,call='OK1ABC'),record(today,band='40m',call='OK2XYZ')]
            log.write_text(export_adi(rows))
            settings=QSettings(str(p/'settings.ini'),QSettings.Format.IniFormat);settings.setValue('path',str(log))
            with patch.dict(os.environ,{'WSJTX_VIEWER_QRZ_DIR':str(p/'qrz'),'WSJTX_VIEWER_DRAFT_DIR':str(p/'drafts'),'WSJTX_VIEWER_CACHE_DIR':str(p/'map')}):
                w=Window(settings);w.timer.stop();w.logger_timer.stop();w.map.source.setCurrentText('Offline')
                w.band.setCurrentText('20m');w.callsign_search.setText('ok2')
                w.periods.button(0).setChecked(True);w.refresh()
                self.assertEqual(w.model.rowCount(),2);self.assertEqual(len(w.map.points),2)
                rows.append(record(today,call='OK2NEW'));log.write_text(export_adi(rows));w.poll()
                self.assertEqual(w.callsign_search.text(),'ok2');self.assertEqual(w.model.rowCount(),3)
                out=p/'filtered.adi'
                with patch.object(QFileDialog,'getSaveFileName',return_value=(str(out),'')):w.export()
                exported=parse_adi(out.read_text());self.assertEqual(len(exported),3)
                self.assertTrue(all('OK2' in value(r,'CALL') and value(r,'BAND')=='20m' for r in exported))
                w.callsign_search.clear();self.assertEqual(w.model.rowCount(),4)
                w.close()
