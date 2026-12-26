import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from updates import asset_name, select_release, validate_member, extract_package, version_tuple, VERSION

class UpdateTests(unittest.TestCase):
    def test_platform_and_version(self):
        self.assertIn('macos-arm64', asset_name('darwin','arm64'))
        self.assertIn('macos-x64', asset_name('darwin','x86_64'))
        self.assertIn('windows-x64', asset_name('win32','AMD64'))
        self.assertTrue(asset_name('linux','x86_64').endswith('.tar.gz'))
        with self.assertRaises(ValueError): asset_name('linux','arm64')
        self.assertGreater(version_tuple('v0.10.0'),version_tuple('0.2.1'))

    def test_release_selection_and_integrity_requirement(self):
        major,minor,patch_number=version_tuple(VERSION)
        newer=f'v{major}.{minor}.{patch_number+1}'
        data={'tag_name':newer,'assets':[{'name':'app.zip','browser_download_url':f'https://github.com/Podly27/wsjtx-log-viewer/releases/download/{newer}/app.zip','digest':'sha256:'+'a'*64}]}
        with patch('updates.asset_name',return_value='app.zip'):
            self.assertEqual(select_release(data)[0],newer)
            data['assets'][0]['digest']=''
            with self.assertRaises(ValueError):select_release(data)
            data['tag_name']='v'+VERSION;self.assertIsNone(select_release(data))
            data['tag_name']='v0.0.0';self.assertIsNone(select_release(data))
            data['tag_name']=newer;data['prerelease']=True;self.assertIsNone(select_release(data))

    def test_archive_paths(self):
        for path in ('../escape','/absolute','app/../../escape','C:/escape','app\\escape'):
            with self.assertRaises(ValueError):validate_member(path)
        validate_member('app/Framework/Versions/Current','A')
        with self.assertRaises(ValueError):validate_member('app/link','../../escape')
        with tempfile.TemporaryDirectory() as d:
            archive=Path(d)/'app.zip'
            with zipfile.ZipFile(archive,'w') as z:z.writestr('../escape','bad')
            with self.assertRaises(ValueError):extract_package(archive,Path(d)/'out')
            self.assertFalse((Path(d)/'escape').exists())

    def test_detached_installer_replaces_and_restarts(self):
        import subprocess
        import sys
        import time
        if sys.platform == 'win32':
            self.skipTest('POSIX installer integration test')
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);target=base/'installed';target.mkdir();(target/'old').write_text('previous')
            stage=base/'stage';stage.mkdir();package=stage/'WSJTX-Log-Viewer';package.mkdir()
            marker=base/'restarted';exe=package/'WSJTX-Log-Viewer'
            exe.write_text('#!/bin/sh\ntouch "'+str(marker)+'"\n');exe.chmod(0o755)
            code='import sys;from pathlib import Path;import updates;sys.platform="linux";updates.launch_installer(*map(Path,sys.argv[1:]))'
            subprocess.run([sys.executable,'-c',code,str(stage),str(package),str(target)],check=True)
            for _ in range(100):
                if marker.exists():break
                time.sleep(.05)
            self.assertTrue(marker.exists())
            self.assertTrue((stage/'previous-version/old').exists())
            self.assertTrue((target/'WSJTX-Log-Viewer').exists())
