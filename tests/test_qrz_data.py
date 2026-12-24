import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import Qt, QSettings
from PySide6.QtWidgets import QApplication, QFileDialog
from core import value, grid_location, export_adi, parse_adi
from qrz import QrzClient
from qrz_data import (coordinates_grid, profile_from_response, profile_grid,
                      station_details, export_records)


class QrzDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_grid_roundtrip_and_poles(self):
        for grid in ('AA00','RR99','JO70CD','JN89AB12','DM32AF','AA00AA00','RR99XX99'):
            self.assertEqual(coordinates_grid(*grid_location(grid),len(grid)),grid)
        self.assertEqual(coordinates_grid(-180,-90),'AA00AA00')
        self.assertEqual(coordinates_grid(180,90),'RR99XX99')
        for lon,lat in [(181,0),(0,float('nan'))]:
            with self.assertRaises(ValueError): coordinates_grid(lon,lat)

    def test_profile_name_independent_of_location_and_precision(self):
        p=profile_from_response({'Callsign':{'call':'TEST1','fname':'Alice','name':'Example','grid':'jo70cd'}},'TEST1')
        self.assertEqual(p['name'],'Alice Example');self.assertEqual(p['grid'],'JO70CD')
        self.assertEqual(station_details({'CALL':('TEST1','')},p)['location'],grid_location('JO70CD'))
        p=profile_from_response({'Callsign':{'call':'TEST1','name_fmt':'Alice E.','lat':'50.12567','lon':'14.23456','geoloc':'user','grid':'JO70CD'}},'TEST1')
        self.assertEqual(len(p['grid']),8);self.assertEqual(p['name'],'Alice E.')
        self.assertTrue(p['grid'].startswith('JO70CD'))
        name_only=profile_from_response({'Callsign':{'call':'TEST1','fname':'Alice','lat':'nan','lon':'14','grid':'bad'}},'TEST1')
        self.assertEqual(name_only['name'],'Alice');self.assertEqual(name_only['grid'],'')
        self.assertIsNone(station_details({},name_only)['location'])
        self.assertIsNone(profile_from_response({'Callsign':{'call':'OTHER','fname':'Alice'}},'TEST1'))
        for source in ('dxcc','state','zip','none'):
            coarse=profile_from_response({'Callsign':{'call':'TEST1','fname':'Alice','lat':'50','lon':'14','grid':'JO70AA','geoloc':source}},'TEST1')
            self.assertEqual(coarse['name'],'Alice');self.assertFalse(coarse['grid']);self.assertNotIn('lon',coarse)
        grid_only=profile_from_response({'Callsign':{'call':'TEST1','grid':'JO70CD','lat':'50.125','lon':'14.20833','geoloc':'grid'}},'TEST1')
        self.assertEqual(grid_only['grid'],'JO70CD')  # no invented 8-character precision
        self.assertEqual(profile_grid({'grid':'JO70','lat':50.5,'lon':15,'source':'grid'}),'JO70')

    def test_export_overlay_and_historical_qso_priority(self):
        profile={'name':'Alice Example','grid':'JO70CD12','source':'grid'}
        rows=[{'CALL':('TEST1',''),'GRIDSQUARE':('JO70','G'),'APP_CUSTOM':('unchanged','S')},
              {'CALL':('TEST1','')},
              {'CALL':('TEST1',''),'GRIDSQUARE':('JN89AB34',''),'NAME':('QSO name','')}]
        before=json.dumps(rows)
        self.assertEqual(station_details(rows[0],profile)['grid'],'JO70CD12')
        self.assertEqual(station_details(rows[1],profile)['grid'],'JO70CD12')
        old=station_details(rows[2],profile)
        self.assertEqual(old['grid'],'JN89AB34');self.assertFalse(old['qrz_location']);self.assertEqual(old['name'],'QSO name')
        exported=export_records(rows,{'TEST1':profile})
        self.assertEqual([value(r,'GRIDSQUARE') for r in exported],['JO70','JO70','JN89'])
        self.assertEqual(exported[0]['GRIDSQUARE'][1],'G');self.assertEqual(exported[0]['APP_CUSTOM'],rows[0]['APP_CUSTOM'])
        self.assertEqual(value(exported[0],'NAME'),'Alice Example');self.assertEqual(value(exported[2],'NAME'),'QSO name')
        self.assertEqual(json.dumps(rows),before)
        self.assertEqual([value(r,'GRIDSQUARE') for r in parse_adi(export_adi(exported))],['JO70','JO70','JN89'])

    def test_legacy_cache_refetch_and_name_only_cache_survives_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'cache.json';path.write_text(json.dumps({'TEST1':{'lat':50.12567,'lon':14.23456,'source':'user'}}))
            c=QrzClient(path);c.credentials('user','password');c.key='key';requests=[]
            def post(params,callback):
                requests.append(params);callback({'Session':{'Key':'key'},'Callsign':{'call':'TEST1','fname':'Alice'}})
            c.post=post;c.start(['TEST1']);c.timer.stop();c.next_call()
            self.assertEqual(len(requests),1);self.assertEqual(c.positions['TEST1']['name'],'Alice')
            c=QrzClient(path);c.credentials('user','password');c.key='key';c.post=post
            self.assertEqual(c.positions['TEST1']['name'],'Alice');c.start(['TEST1']);self.assertEqual(len(requests),1)
            disk=path.read_text();self.assertNotIn('password',disk);self.assertNotIn('"key"',disk)

    def test_gui_table_sort_map_and_real_export(self):
        from app import Window
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);log=p/'test.adi';row={'CALL':('TEST1',''),'QSO_DATE':('20261224',''),'TIME_ON':('110000',''),'BAND':('20m','')}
            log.write_text(export_adi([row]));original=log.read_bytes()
            settings=QSettings(str(p/'settings.ini'),QSettings.Format.IniFormat);settings.setValue('path',str(log))
            with patch.dict(os.environ,{'WSJTX_VIEWER_QRZ_DIR':str(p/'qrz'),'WSJTX_VIEWER_DRAFT_DIR':str(p/'drafts'),'WSJTX_VIEWER_CACHE_DIR':str(p/'map')}):
                w=Window(settings);w.timer.stop();w.logger_timer.stop();w.map.source.setCurrentText('Offline')
                w.qrz.positions={'TEST1':{'name':'Alice','grid':'JO70CD12','source':'grid'}};w.refresh_qrz()
                self.assertEqual(w.model.data(w.model.index(0,9),Qt.ItemDataRole.DisplayRole),'Alice')
                self.assertEqual(w.model.data(w.model.index(0,8),Qt.ItemDataRole.DisplayRole),'JO70CD12')
                self.assertEqual(w.map.station_location(w.model.records[0]),grid_location('JO70CD12'))
                self.assertIn('QRZ profile',w.model.data(w.model.index(0,8),Qt.ItemDataRole.ToolTipRole))
                out=p/'export.adi'
                with patch.object(QFileDialog,'getSaveFileName',return_value=(str(out),'')):w.export()
                exported=parse_adi(out.read_text())[0]
                self.assertEqual(value(exported,'NAME'),'Alice');self.assertEqual(value(exported,'GRIDSQUARE'),'JO70')
                self.assertEqual(log.read_bytes(),original);self.assertFalse(value(w.records[0],'GRIDSQUARE'))
                settings.setValue('qrz/enabled',False);w.refresh_qrz()
                self.assertEqual(w.model.data(w.model.index(0,9),Qt.ItemDataRole.DisplayRole),'')
                self.assertIsNone(w.map.station_location(w.model.records[0]));w.close()
