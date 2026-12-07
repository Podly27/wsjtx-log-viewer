import os,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from qrz import QrzClient,parse_response,position_from_response
from detailmap import detailed_map_class
from core import grid_location

XML=b'''<QRZDatabase xmlns="http://xmldata.qrz.com"><Callsign><call>TEST1</call><lat>50.12567</lat><lon>14.23456</lon><geoloc>user</geoloc></Callsign><Session><Key>test-session</Key></Session></QRZDatabase>'''

class QrzTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_namespace_coordinates_and_invalid_data(self):
        data=parse_response(XML);p=position_from_response(data,'TEST1')
        self.assertEqual(p['lon'],14.23456);self.assertEqual(p['lat'],50.12567)
        self.assertIsNone(position_from_response(data,'TEST1/P'))
        for lat,lon,geo in [('nan','14','user'),('91','14','user'),('50','181','user'),('50','14','dxcc')]:
            self.assertIsNone(position_from_response({'Callsign':{'call':'TEST1','lat':lat,'lon':lon,'geoloc':geo}},'TEST1'))
    def test_download_deduplicates_and_cache_contains_no_credentials(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'positions.json';c=QrzClient(path);c.credentials('login-user','private-password');c.key='test-session'
            requests=[]
            def post(params,callback):requests.append(params);callback(parse_response(XML))
            c.post=post;c.start(['TEST1','TEST1']);c.timer.stop()
            self.assertEqual(len(requests),1);self.assertEqual(c.found,1)
            c.next_call();self.assertFalse(c.busy)
            disk=path.read_text();self.assertNotIn('private-password',disk);self.assertNotIn('test-session',disk);self.assertNotIn('login-user',disk)
            self.assertEqual(QrzClient(path).positions['TEST1']['lat'],50.12567)
            c.start(['TEST1']);self.assertEqual(len(requests),1)
    def test_session_relogin_once_and_subscription_error(self):
        with tempfile.TemporaryDirectory() as d:
            c=QrzClient(Path(d)/'cache');c.credentials('user','password');c.key='expired';seen=[]
            def post(params,callback):
                seen.append(params)
                if 'username' in params:callback({'Session':{'Key':'test-session'}})
                elif params['s']=='expired':callback({'Session':{'Error':'Session Timeout'}})
                else:callback(parse_response(XML))
            c.post=post;c.start(['TEST1']);c.timer.stop();c.next_call()
            self.assertEqual(sum('username' in p for p in seen),1);self.assertEqual(c.found,1)
            c.credentials('other','password');c.post=lambda params,callback:callback({'Session':{'Key':'restricted','SubExp':'non-subscriber'}})
            messages=[];c.status.connect(messages.append);c.start(['TEST2']);self.assertFalse(c.busy);self.assertIn('subscription',messages[-1])
    def test_map_uses_qrz_and_grid_fallback(self):
        from app import Map
        with tempfile.TemporaryDirectory() as d:
            previous=os.environ.get('WSJTX_VIEWER_CACHE_DIR');os.environ['WSJTX_VIEWER_CACHE_DIR']=d
            m=detailed_map_class(Map)();m.qrz_positions={'TEST1':{'lat':50.12567,'lon':14.23456}}
            r={'CALL':('TEST1',''),'GRIDSQUARE':('JO70','')}
            self.assertEqual(m.station_location(r),(14.23456,50.12567))
            m.use_qrz_positions=False;self.assertEqual(m.station_location(r),grid_location('JO70'))
            m.close()
            if previous is None:os.environ.pop('WSJTX_VIEWER_CACHE_DIR',None)
            else:os.environ['WSJTX_VIEWER_CACHE_DIR']=previous
