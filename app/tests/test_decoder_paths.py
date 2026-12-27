import pathlib, tempfile, unittest
from decoder_paths import decoder_bin

class DecoderPathsTest(unittest.TestCase):
    def test_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)
            self.assertEqual(decoder_bin(base),base/'decoder/bin')
    def test_explicit_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)
            pointer=base/'decoder-current'
            pointer.symlink_to(base/'new')
            self.assertEqual(decoder_bin(base),pointer/'bin')
            pointer.unlink()
            self.assertEqual(decoder_bin(base),base/'decoder/bin')
