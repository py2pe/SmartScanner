import io,json,pathlib,sqlite3,tarfile,tempfile,unittest
import recovery
class Recovery(unittest.TestCase):
    def test_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);data=root/'data';data.mkdir()
            (data/'config.json').write_text('{}')
            (data/'server.env').write_text('SMARTSCANNER_PASSWORD=test\n')
            with sqlite3.connect(data/'scanner.sqlite3') as d:d.execute('CREATE TABLE test(n)')
            (data/'recordings').mkdir();(data/'recordings'/'example.wav').write_bytes(b'WAV')
            (root/'manifest.json').write_text(json.dumps({'format':1,'includes_audio':True}))
            (root/'listeners.json').write_text('{}')
            arc=root/'backup.tar.gz'
            with tarfile.open(arc,'w:gz') as t:
                for n in ('data','manifest.json','listeners.json'):t.add(root/n,arcname=n)
            stage=root/'stage';stage.mkdir();recovery.extract_checked(arc,stage)
            self.assertEqual((stage/'data/recordings/example.wav').read_bytes(),b'WAV')
            self.assertTrue((stage/'listeners.json').is_file())
    def test_reject_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);arc=root/'bad.tar.gz';stage=root/'stage';stage.mkdir()
            with tarfile.open(arc,'w:gz') as t:
                m=tarfile.TarInfo('data/../../escape');m.size=1;t.addfile(m,io.BytesIO(b'x'))
            with self.assertRaises(ValueError):recovery.extract_checked(arc,stage)
            self.assertFalse((root/'escape').exists())
    def test_reject_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);arc=root/'bad.tar.gz';stage=root/'stage';stage.mkdir()
            with tarfile.open(arc,'w:gz') as t:
                m=tarfile.TarInfo('data/config.json');m.type=tarfile.SYMTYPE;m.linkname='/etc/passwd';t.addfile(m)
            with self.assertRaises(ValueError):recovery.extract_checked(arc,stage)
if __name__=='__main__':unittest.main()
