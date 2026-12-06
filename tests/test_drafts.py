import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from drafts import DraftStore
from core import export_adi,parse_adi,value,filtered
from test_core import record

def fields(r,**changes):
    data={k:value(r,k) for k in ['CALL','QSO_DATE','TIME_ON','BAND','MODE','FREQ','RST_SENT','RST_RCVD','GRIDSQUARE','NAME']}
    data['MODE']='FT8';data.update(changes);return data

class DraftTests(unittest.TestCase):
    def test_temporary_file_recovery_export_and_append(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'wsjtx_log.adi';r=record();path.write_text(export_adi([r]));original=path.read_bytes()
            store=DraftStore(path,Path(d)/'drafts');store.stage([r],0,fields(r,CALL='OK2IKT',BAND='40m'))
            self.assertTrue(store.path.exists());self.assertEqual(path.read_bytes(),original)
            restored=DraftStore(path,Path(d)/'drafts');later=record(call='K1ABC')
            rows,changed,origins=restored.overlay([r,later])
            self.assertEqual(value(rows[0],'CALL'),'OK2IKT');self.assertEqual(rows[1],later)
            self.assertIn('CALL',changed[id(rows[0])]);self.assertEqual(origins[id(rows[0])],0)
            exported=parse_adi(export_adi(filtered(rows,band='40m')))
            self.assertEqual(len(exported),1);self.assertEqual(value(exported[0],'CALL'),'OK2IKT')
    def test_commit_latest_appends_backup_and_clear(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'wsjtx_log.adi';r=record();later=record(call='K1ABC')
            store=DraftStore(path,Path(d)/'drafts');store.stage([r],0,fields(r,CALL='OK2IKT'))
            path.write_text(export_adi([r,later]));snapshot=path.read_bytes()
            with self.assertRaises(RuntimeError):store.commit(lambda:True)
            self.assertEqual(path.read_bytes(),snapshot)
            backup=store.commit(lambda:False)
            self.assertEqual(backup.read_bytes(),snapshot)
            rows=parse_adi(path.read_text());self.assertEqual(value(rows[0],'CALL'),'OK2IKT');self.assertEqual(rows[1],later)
            self.assertFalse(store.path.exists());self.assertFalse(store.entries)
    def test_conflict_retains_draft_and_original(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'wsjtx_log.adi';r=record()
            store=DraftStore(path,Path(d)/'drafts');store.stage([r],0,fields(r,CALL='OK2IKT'))
            path.write_text(export_adi([record(call='EXTERNAL')]))
            snapshot=path.read_bytes()
            with self.assertRaises(RuntimeError):store.commit(lambda:False)
            self.assertTrue(store.path.exists());self.assertEqual(path.read_bytes(),snapshot)
    def test_duplicate_qsos_and_reverting(self):
        with tempfile.TemporaryDirectory() as d:
            r=record();r['MODE']=('FT8','');store=DraftStore(Path(d)/'log.adi',Path(d)/'drafts')
            store.stage([r,r],1,fields(r,CALL='SECOND'))
            rows,_,_=store.overlay([r,r]);self.assertEqual(rows[0],r);self.assertEqual(value(rows[1],'CALL'),'SECOND')
            store.stage([r,r],1,fields(r));self.assertFalse(store.entries);self.assertFalse(store.path.exists())
