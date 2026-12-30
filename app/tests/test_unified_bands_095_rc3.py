import copy,json,pathlib,tempfile,threading,unittest,urllib.request,urllib.error,base64,sys,types
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from scanner import App,ROOT,handler,validate
from receiver_ranges import active_receiver,recording_policy,recording_protocols_for_interval,has_recording_mode,window_plan
from admin_config import receiver_candidate,range_edit_revision,AuthorizationConflict
from auto_digital import scoped_protocols,Scheduler,entry_valid
from digital import authorized_match
from fm_discovery import allowed,FMDiscovery
from fm_native import fm_candidates

def fixture():
    c=json.loads((ROOT/'config.json').read_text())
    r=c['receivers'][0];r.pop('start_hz');r.pop('stop_hz')
    r['ranges']=[dict(start_hz=144000000,stop_hz=148000000,protocols=['fm','dmr']),
                 dict(start_hz=370000000,stop_hz=380000000,protocols=['tetra'])]
    r['protocols']=['fm','dmr','tetra'];c['receivers']=[r]
    return c,r

def request(c,ranges,confirm=True,action='bands',**kw):
    return dict(action=action,id=1,ranges=ranges,unified=True,revision=range_edit_revision(c),confirm_authorized=confirm,**kw)

class UnifiedBands(unittest.TestCase):
    def test_record_directly_without_legacy_global_flags(self):
        c,r=fixture();bands=[dict(b,recording_policy='record') for b in r['ranges']]
        new=receiver_candidate(c,request(c,bands));rx=new['receivers'][0]
        # Authorization is a property of the band, not another copied range list.
        self.assertFalse(new['automatic_fm_enabled']);self.assertFalse(new['automatic_digital_enabled'])
        self.assertEqual(new['automatic_fm_scopes'],[]);self.assertEqual(new['automatic_digital_scopes'],[])
        self.assertTrue(allowed(new,rx,146100000))
        self.assertEqual(scoped_protocols(new,rx,146520000),{'dmr'})
        self.assertEqual(scoped_protocols(new,rx,371000000),{'tetra'})
        self.assertFalse(allowed(new,rx,371000000));self.assertFalse(allowed(new,rx,200000000))
        self.assertEqual(scoped_protocols(new,rx,200000000),set())
        self.assertTrue(has_recording_mode(new,{'fm'}))
        self.assertEqual(len(window_plan(rx,new['step_hz'])),len(window_plan(r,c['step_hz'])))
        # Exercise prerequisite validation without requiring host RTL binaries.
        with patch.dict(sys.modules,{'webrtcvad':types.ModuleType('webrtcvad')}),patch('scanner.shutil.which',return_value='/usr/bin/rtl_fm'):
            validate(new)
    def test_consent_and_stale_revision(self):
        c,r=fixture();bands=[dict(b,recording_policy='record') for b in r['ranges']]
        with self.assertRaisesRegex(ValueError,'Confirme'):receiver_candidate(c,request(c,bands,False))
        with self.assertRaisesRegex(ValueError,'editor de faixas'):receiver_candidate(c,dict(request(c,bands),revision='stale'))
        with self.assertRaises(ValueError):receiver_candidate(c,dict(action='bands',id=1,ranges=bands))
        self.assertNotIn('recording_policy',c['receivers'][0]['ranges'][0])
    def test_scan_only_overrides_legacy_even_with_other_receiver(self):
        c,r=fixture()
        # The global exact authorizations remain valid through RTL2, not RTL1.
        c['receivers'].append(dict(copy.deepcopy(r),id=2,serial='other'))
        c.update(digital_enabled=True,digital_authorized=[dict(hz=146520000,mode='dmr')],
                 recording_enabled=True,authorized_fm_hz=[146100000])
        bands=[dict(b,recording_policy='scan') for b in r['ranges']]
        new=receiver_candidate(c,request(c,bands,False));rx=new['receivers'][0];other=new['receivers'][1]
        self.assertEqual(new['authorized_fm_hz'],[146100000])
        self.assertEqual(new['digital_authorized'],c['digital_authorized'])
        self.assertEqual(recording_protocols_for_interval(rx,146520000),set())
        self.assertIsNone(authorized_match(new,rx,146520000))
        self.assertIsNotNone(authorized_match(new,other,146520000))
        narrow=active_receiver(rx,144000000,148000000)
        self.assertEqual(narrow['protocols'],[]);self.assertEqual(recording_policy(narrow,146100000),'scan')
        self.assertFalse(allowed(new,narrow,146100000))
        self.assertEqual(scoped_protocols(new,narrow,146520000),set())
        with tempfile.TemporaryDirectory() as tmp:
            app=App(new,pathlib.Path(tmp),True)
            self.assertFalse(app.fm_allowed(narrow,146100000))
            self.assertTrue(app.fm_allowed(other,146100000))
    def test_scan_only_conflict_and_confirmation(self):
        c,r=fixture()
        c.update(digital_enabled=True,digital_authorized=[dict(hz=146520000,mode='dmr')])
        bands=[dict(b,recording_policy='scan') for b in r['ranges']]
        req=request(c,bands,False)
        with self.assertRaises(AuthorizationConflict) as exc:receiver_candidate(c,req)
        self.assertIn('146.52',str(exc.exception))
        new=receiver_candidate(c,dict(req,confirm_conflicts=exc.exception.token))
        self.assertFalse(new['digital_enabled']);self.assertEqual(new['digital_authorized'],[])
        validate(new)
    def test_legacy_upgrade_preserves_old_scopes_without_enabling_new_ones(self):
        c,r=fixture();c.update(digital_enabled=True,digital_authorized=[dict(hz=146520000,mode='dmr')])
        self.assertEqual(scoped_protocols(c,r,146520000),set())
        self.assertIsNotNone(authorized_match(c,r,146520000))
        bands=[dict(r['ranges'][0],recording_policy='legacy'),dict(r['ranges'][1],recording_policy='record')]
        new=receiver_candidate(c,request(c,bands));rx=new['receivers'][0]
        self.assertEqual(new['digital_authorized'],c['digital_authorized'])
        self.assertEqual(scoped_protocols(new,rx,146520000),set())
        self.assertEqual(scoped_protocols(new,rx,371000000),{'tetra'})
        self.assertFalse(has_recording_mode(new,{'fm'}));validate(new)
        # Do not permit an old client to silently discard the new policy.
        with self.assertRaises(ValueError):receiver_candidate(new,dict(action='bands',id=1,ranges=r['ranges']))
    def test_new_band_does_not_enable_dormant_scopes_on_other_receiver(self):
        c,r=fixture()
        c['receivers'].append(dict(copy.deepcopy(r),id=2,serial='other'))
        c['automatic_digital_scopes']=[dict(receiver=2,start_hz=144000000,stop_hz=148000000,protocols=['dmr'])]
        c['automatic_fm_scopes']=[dict(receiver=2,start_hz=144000000,stop_hz=148000000)]
        req=request(c,[dict(b,recording_policy='record') for b in r['ranges']])
        new=receiver_candidate(c,req)
        self.assertEqual(scoped_protocols(new,new['receivers'][1],146520000),set())
        self.assertFalse(allowed(new,new['receivers'][1],146100000))
        self.assertEqual(new['automatic_fm_scopes'],c['automatic_fm_scopes'])
        self.assertEqual(new['automatic_digital_scopes'],c['automatic_digital_scopes'])
    def test_scheduler_and_fm_candidate_eligibility(self):
        c,r=fixture();new=receiver_candidate(c,request(c,[dict(b,recording_policy='record') for b in r['ranges']]))
        narrow=active_receiver(new['receivers'][0],144000000,148000000)
        h=types.SimpleNamespace(hz=146520000,width=9000,snr=22)
        e=Scheduler().choose(new,narrow,[h],lambda hz:False,lambda hz:False,lambda hz:False,now=1)
        self.assertEqual(e['protocols'],['dmr']);self.assertTrue(entry_valid(new,narrow,e))
        self.assertEqual(FMDiscovery().candidates(new,narrow,[h],lambda hz:False,lambda hz:False,1),[h])
        self.assertFalse(allowed(new,narrow,370500000))
    def test_http_approval_and_persistence(self):
        c,r=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            app=App(c,pathlib.Path(tmp),True)
            srv=ThreadingHTTPServer(('127.0.0.1',0),handler(app,'secret'))
            t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
            def req(path,payload=None):
                headers={'Authorization':'Basic '+base64.b64encode(b'admin:secret').decode()}
                if payload is not None:headers['Content-Type']='application/json'
                with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{srv.server_port}'+path,None if payload is None else json.dumps(payload).encode(),headers),timeout=4) as res:return json.load(res)
            try:
                status=req('/api/status');self.assertEqual(status['range_edit_revision'],range_edit_revision(app.cfg))
                bands=[dict(r['ranges'][0],recording_policy='scan'),dict(r['ranges'][1],recording_policy='record')]
                payload=request(app.cfg,bands,False)
                with self.assertRaises(urllib.error.HTTPError) as denied:req('/api/action',payload)
                self.assertEqual(denied.exception.code,400);denied.exception.close()
                self.assertFalse((app.base/'config.json').exists())
                self.assertTrue(req('/api/action',dict(payload,confirm_authorized=True))['ok'])
                stored=json.loads((app.base/'config.json').read_text());validate(stored)
                self.assertEqual(stored['receivers'][0]['ranges'],bands)
                self.assertEqual(scoped_protocols(stored,stored['receivers'][0],371000000),{'tetra'})
                self.assertIsNone(authorized_match(stored,stored['receivers'][0],146520000))
            finally:srv.shutdown();srv.server_close();t.join(3)
    def test_add_receiver_with_single_consent(self):
        c,r=fixture();c['receivers']=[]
        bands=[dict(r['ranges'][1],recording_policy='record')]
        req=request(c,bands,action='add_receiver',serial='new')
        result=receiver_candidate(c,req,[dict(serial='new',model='Blog V4')]);validate(result)
        self.assertEqual(scoped_protocols(result,result['receivers'][0],371000000),{'tetra'})
        with self.assertRaises(ValueError):receiver_candidate(c,dict(req,confirm_authorized=False),[dict(serial='new',model='Blog V4')])
    def test_invalid_policy_rejected(self):
        c,r=fixture();r['ranges'][0]['recording_policy']='unknown'
        with self.assertRaises(ValueError):validate(c)
