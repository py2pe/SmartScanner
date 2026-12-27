import pathlib,sys,tempfile,unittest
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from usb_watchdog import Watchdog,locate,run_reset
from radio import RTL,IQReadError

class WatchdogTests(unittest.TestCase):
    def test_threshold_cooldown_recovery(self):
        w=Watchdog()
        self.assertFalse(w.fault(0))
        self.assertFalse(w.fault(10))
        self.assertTrue(w.fault(20))
        self.assertFalse(w.fault(30))
        self.assertTrue(w.fault(81))
        w.success()
        self.assertEqual(w.resets,1)
        self.assertEqual(w.attempts,2)
        self.assertFalse(w.fault(85))
    def test_intermittent_and_expiration(self):
        w=Watchdog()
        self.assertFalse(w.fault(0));w.healthy()
        self.assertFalse(w.fault(121));w.healthy()
        self.assertFalse(w.fault(130));w.healthy()
        self.assertTrue(w.fault(140))
    def test_only_exact_unique_rtl_serial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp)
            def add(name,v,p,serial,bus,addr):
                d=root/name;d.mkdir()
                for k,value in {'idVendor':v,'idProduct':p,'serial':serial,'busnum':bus,'devnum':addr,'dev':'189:1'}.items():
                    (d/k).write_text(str(value)+'\n')
            add('2-1','0bda','2838','10000001',2,6)
            add('2-2','8087','1234','10000001',2,7)
            add('2-3','0bda','2838','10000002',2,8)
            self.assertEqual(str(locate('10000001',root)[1]),'/dev/bus/usb/002/006')
            self.assertEqual(str(locate('10000002',root)[1]),'/dev/bus/usb/002/008')
            with self.assertRaises(RuntimeError):locate('unknown',root)
            add('2-4','0bda','2838','10000001',2,9)
            with self.assertRaises(RuntimeError):locate('10000001',root)
    def test_iq_error_specific(self):
        r=RTL.__new__(RTL)
        with patch.object(r,'_exchange',side_effect=TimeoutError('test')):
            with self.assertRaises(IQReadError):r.read(1024)
