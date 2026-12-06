import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import parse_adi,export_adi,value
from editing import save_record,record_spans,validate
from test_core import record

class EditingTests(unittest.TestCase):
    def test_backup_unknown_fields_preserved_and_only_target_changes(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'wsjtx_log.adi'
            first=record(call='FIRST'); second=record(call='SECOND');second['APP_X']=('a<EOR>b','S')
            snapshot=export_adi([first,second]).encode();path.write_bytes(snapshot)
            fields={k:value(second,k) for k in ['CALL','QSO_DATE','TIME_ON','BAND','MODE','FREQ','RST_SENT','RST_RCVD','GRIDSQUARE','NAME']}
            fields['CALL']='OK2IKT'
            fields['MODE']='FT8'
            backup=save_record(path,snapshot,1,fields,lambda:False)
            self.assertEqual(backup.read_bytes(),snapshot)
            result=parse_adi(path.read_text());self.assertEqual(result[0],first)
            self.assertEqual(value(result[1],'CALL'),'OK2IKT');self.assertEqual(result[1]['APP_X'],('a<EOR>b','S'))
    def test_concurrent_change_and_running_logger_are_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'wsjtx_log.adi';snapshot=export_adi([record()]).encode();path.write_bytes(snapshot)
            fields={k:value(record(),k) for k in ['CALL','QSO_DATE','TIME_ON','BAND','MODE','FREQ','RST_SENT','RST_RCVD','GRIDSQUARE','NAME']}
            fields['MODE']='FT8'
            with self.assertRaises(RuntimeError):save_record(path,snapshot,0,fields,lambda:True)
            path.write_bytes(snapshot+b' ')
            with self.assertRaises(RuntimeError):save_record(path,snapshot,0,fields,lambda:False)
            self.assertEqual(path.read_bytes(),snapshot+b' ')
    def test_invalid_date_is_rejected(self):
        fields={k:value(record(),k) for k in ['CALL','QSO_DATE','TIME_ON','BAND','MODE','FREQ','RST_SENT','RST_RCVD','GRIDSQUARE','NAME']}
        fields['QSO_DATE']='20260230'
        with self.assertRaises(ValueError):validate(fields)
