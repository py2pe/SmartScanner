import unittest
from types import SimpleNamespace
import numpy as np
from dsp import Hit
from auto_digital import Scheduler
from fm_discovery import FMDiscovery
from multichannel import candidates,same_carrier

class CarrierGuardTest(unittest.TestCase):
    def setUp(self):
        self.r={'id':3,'start_hz':390000000,'stop_hz':400000000,'protocols':['dmr','tetra'],'snr_db':9}
        self.cfg={'receivers':[self.r],'automatic_digital_enabled':True,'automatic_digital_scopes':[
            {'receiver':3,'start_hz':390000000,'stop_hz':400000000,'protocols':['dmr','tetra']}],
            'digital_enabled':False,'automatic_fm_enabled':False,'recording_enabled':False,
            'authorized_fm_hz':[],'snr_db':9,'sample_rate':2400000,'fft_size':4096}
        self.app=SimpleNamespace(cfg=self.cfg,decoder={'integrated':True,'available':True},
                                 blocked=lambda h:False,fm_allowed=lambda r,h:False,
                                 fm_attempts={},digital_attempts={})
        self.center=393990000
    def select(self,hits,visited=None):
        return candidates(self.app,self.r,self.center,hits,[np.full(4096,-80.)]*2,
                          np.zeros(480000,np.complex64),Scheduler(),FMDiscovery(),visited or {})
    def test_reported_duplicate_pair(self):
        rows=self.select([Hit(393950500,21000,31),Hit(393953000,21000,30)])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['hz'],393950500)
    def test_later_fft_fragment_cannot_open_second_decoder(self):
        rows=self.select([Hit(393953000,19000,30),Hit(393958500,8000,29)],
                         {393950500:'tetra'})
        self.assertFalse(rows)
    def test_distinct_tetra_carriers(self):
        rows=self.select([Hit(393950000,21000,30),Hit(393975000,21000,29)])
        self.assertEqual(len(rows),2)
    def test_narrow_neighbours_are_preserved(self):
        rows=self.select([Hit(393950000,8000,30),Hit(393956250,8000,29)])
        self.assertEqual(len(rows),2)
    def test_tetra_candidate_against_narrow_reservation(self):
        rows=self.select([Hit(393958000,21000,30),Hit(393975000,21000,28)],{393950000:'auto'})
        self.assertEqual([e['hz'] for e in rows],[393975000])
    def test_guard_symmetric(self):
        self.assertTrue(same_carrier(100000,'tetra',108000,'auto'))
        self.assertTrue(same_carrier(108000,'auto',100000,'tetra'))
        self.assertFalse(same_carrier(100000,'auto',106250,'auto'))
