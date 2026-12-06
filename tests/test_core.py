import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import *

def record(date='20261206', band='20m', call='OK1ABC'):
    return {k:(v,'') for k,v in dict(QSO_DATE=date, BAND=band, CALL=call, TIME_ON='123456', GRIDSQUARE='JO70').items()}

class CoreTests(unittest.TestCase):
    def test_roundtrip_unknown_typed_and_embedded_tags(self):
        r = record(); r['APP_CUSTOM'] = ('a<EOR>b', 'S')
        self.assertEqual(parse_adi(export_adi([r])), [r])
    def test_headerless_case_and_partial_record(self):
        self.assertEqual(len(parse_adi('<call:3>ABC<eor><call:8>AB')), 1)
    def test_filters_boundaries(self):
        now = datetime(2026,12,6,tzinfo=timezone.utc)
        rows = [record('20261129'), record('20261130'), record(), record('20261207')]
        self.assertEqual(len(filtered(rows,'Last 7 days',now=now)), 2)
        self.assertEqual(len(filtered(rows,'Today',now=now)), 1)
        self.assertEqual(len(filtered(rows,'All','40m',now)), 0)
        self.assertEqual(len(filtered(rows,'All',now=now)), 4)
    def test_calendar_boundaries(self):
        rows = [record('20260228'),record('20260227')]
        self.assertEqual(len(filtered(rows,'Last month',now=datetime(2026,3,31))),1)
        self.assertEqual(len(filtered(rows,'Last year',now=datetime(2027,2,28))),1)
    def test_grid(self):
        self.assertEqual(grid_location('JO70'), (15.,50.5))
        self.assertIsNotNone(grid_location('FN31pr'))
        self.assertIsNone(grid_location('ZZ99'))
    def test_live_append_replace_delete_truncate(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'wsjtx_log.adi'; path.write_text(export_adi([record()]))
            reader = LogReader(path)
            self.assertEqual(len(reader.read_if_changed()),1)
            self.assertIsNone(reader.read_if_changed())
            with path.open('a') as f: f.write('<CALL:3>ABC')
            self.assertEqual(len(reader.read_if_changed()),1)
            with path.open('a') as f: f.write('<EOR>')
            self.assertEqual(len(reader.read_if_changed()),2)
            replacement = Path(d)/'replacement'; replacement.write_text(export_adi([record(call='NEW')]))
            replacement.replace(path)
            self.assertEqual(value(reader.read_if_changed()[0],'CALL'),'NEW')
            path.unlink()
            with self.assertRaises(FileNotFoundError): reader.read_if_changed()
            path.write_text(''); self.assertEqual(reader.read_if_changed(),[])

if __name__ == '__main__': unittest.main()
