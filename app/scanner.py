from decoder_paths import decoder_bin
import argparse,base64,datetime as dt,hmac,json,logging,os,pathlib,sqlite3,threading,time,wave,shutil,subprocess,signal
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse,parse_qs
import numpy as np
from dsp import windows,spectrum,detect,persistent,FM
from radio import RTL,IQReadError
from usb_watchdog import Watchdog,run_reset
from digital import authorized_match,validate_digital,scan_voice
from fm_native import fm_candidates,scan_fm
from auto_digital import validate_auto,Scheduler
from fm_discovery import FMDiscovery, evidence, allowed as auto_fm_allowed, defaults, validate_fm_auto
import archive
from audio_gain import validate_audio_gain, DEFAULT_GAINS
import accounts
import copy
from receiver_ranges import receiver_ranges, contains, active_receiver, window_plan, validate_receivers, recording_policy, recording_protocols_for_interval, has_recording_mode
from receiver_setup import inventory
from admin_config import receiver_candidate, authorization_candidate, authorization_revision, range_edit_revision, AuthorizationConflict
from multichannel import run_window
from afc import validate_afc
from rf_gain import SmartGain,validate_gain_config,validate_receiver_gain

ROOT=pathlib.Path(__file__).resolve().parent
LOG=logging.getLogger("scanner")
class ClosingConnection(sqlite3.Connection):
    """Commit or roll back on context exit, then always close the handle."""
    def __exit__(self, *exc):
        try:return super().__exit__(*exc)
        finally:self.close()

class App:
    def __init__(self,cfg,base,simulate=False):
        defaults(cfg);validate_afc(cfg);validate_audio_gain(cfg);cfg.setdefault('multichannel_enabled',False);validate_gain_config(cfg);cfg.setdefault('max_channels_per_rtl',4);cfg.setdefault('slot_blacklist',[]);cfg.setdefault('continuous_limit_seconds',180);cfg.setdefault('usb_watchdog_enabled',True);self.cfg=cfg;self.base=base;self.simulate=simulate
        self.lock=threading.RLock();self.stop=threading.Event()
        self.state={r['id']:{'id':r['id'],'status':'iniciando','hits':[],'center':None} for r in cfg['receivers']}
        self.pause=set();self.skip=set();self.recheck=set();self.restart_requested=False
        self.db=base/'scanner.sqlite3';base.mkdir(parents=True,exist_ok=True)
        self.recorddir=base/'recordings';self.recorddir.mkdir(exist_ok=True)
        with self.connect() as d:
            d.execute('CREATE TABLE IF NOT EXISTS hits(id INTEGER PRIMARY KEY,time TEXT,receiver INT,hz INT,width INT,snr REAL,floor REAL)')
            d.execute('CREATE TABLE IF NOT EXISTS recordings(id INTEGER PRIMARY KEY,time TEXT,receiver INT,hz INT,protocol TEXT,path TEXT,duration REAL)')
            if 'metadata' not in {row[1] for row in d.execute('PRAGMA table_info(recordings)')}:
                d.execute("ALTER TABLE recordings ADD COLUMN metadata TEXT DEFAULT '{}'")
            archive.init(d)
            archive.prune(d,self.base,self.recorddir)
            d.execute('DELETE FROM hits WHERE id NOT IN (SELECT id FROM hits ORDER BY id DESC LIMIT 10000)')
        self.lastlog={}
        self.decoder={'metadata':(decoder_bin(base.parent)/'dsd-neo-smartscanner-meta').is_file() and not simulate,'path':str(decoder_bin(base.parent)/'dsd-neo'),'available':False,'integrated':(decoder_bin(base.parent)/'dsd-neo-smartscanner').is_file() and not simulate}
        if not simulate:
            try:
                result=subprocess.run([self.decoder['path'],'-h'], stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=8)
                self.decoder['available']=result.returncode==0
            except (OSError,subprocess.TimeoutExpired):pass
        self.threads=[]
        self.decoder_slots=threading.BoundedSemaphore(16)
        self.load_sample=None;self.load_at=0;self.cpu_load=0.0
        self.digital_attempts={}
        self.fm_attempts={}
    def connect(self):
        d=sqlite3.connect(self.db,timeout=10,factory=ClosingConnection);d.row_factory=sqlite3.Row
        return d
    def publish_recording(self,time,receiver,hz,protocol,path,duration,metadata):
        ch=archive.channel(hz)
        with self.connect() as d:
            # Last-line guard: don't index short recordings even if another producer
            # bypasses the sample-count checks. Never unlink referenced or external files.
            if duration<archive.MIN_RECORDING_SECONDS:
                if not d.execute('SELECT 1 FROM recordings WHERE path=? LIMIT 1',(path,)).fetchone():
                    p=(self.base/path).resolve()
                    if p.is_relative_to(self.recorddir.resolve()) and p.suffix.lower()=='.wav':
                        p.unlink(missing_ok=True)
                return False
            d.execute("INSERT INTO recordings(time,receiver,hz,protocol,path,duration,metadata,channel_hz) VALUES(?,?,?,?,?,?,?,?)",(time,receiver,hz,protocol,path,duration,metadata,ch))
            archive.prune(d,self.base,self.recorddir,ch)
        return True
    def update(self,i,**kw):
        with self.lock:self.state[i].update(kw)
    def blocked(self,hz):
        with self.lock:
            return any(x['start_hz']<=hz<=x['stop_hz'] for x in self.cfg['blacklist'])
    def auto_block(self,receiver,hz,protocol,duration):
        """Persist a continuous call exclusion only after its WAV was published."""
        with self.lock:
            if self.blocked(hz):return False
            item={'start_hz':int(hz)-3000,'stop_hz':int(hz)+3000,
                  'reason':'continuous','protocol':protocol,'duration_seconds':round(duration,2),
                  'receiver':receiver,'created_at':dt.datetime.now().astimezone().isoformat()}
            self.cfg['blacklist'].append(item)
            try:self.saveconfig()
            except Exception:
                self.cfg['blacklist'].remove(item)
                LOG.exception('Falha ao persistir bloqueio automático de %d Hz',hz)
                return False
            LOG.warning('RTL%d bloqueio automático %d Hz %s após %.2fs de gravação contínua',
                        receiver,hz,protocol,duration)
            self.update(receiver,status='bloqueio automático — transmissão contínua')
            return True
    def allow_new_decoder(self):
        # No new decoder under CPU/memory pressure; never terminate existing voice.
        with self.lock:
            now=time.monotonic()
            if now-self.load_at>=1:
                try:
                    v=list(map(int,pathlib.Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
                    current=(sum(v),v[3]+v[4])
                    if self.load_sample and current[0]>self.load_sample[0]:
                        self.cpu_load=100*(1-(current[1]-self.load_sample[1])/(current[0]-self.load_sample[0]))
                    self.load_sample=current;self.load_at=now
                    self.mem_available=int(next(x.split()[1] for x in pathlib.Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')))
                except (OSError,ValueError,StopIteration):return False
            return self.cpu_load<85 and getattr(self,'mem_available',0)>=512*1024
    def slot_blocked(self,hz,protocol,slot):
        with self.lock:
            return any(abs(b['hz']-hz)<=2000 and b['protocol']==protocol and b['slot']==slot+1 for b in self.cfg.get('slot_blacklist',[]))
    def block_slot(self,receiver,hz,protocol,slot,duration):
        with self.lock:
            if self.slot_blocked(hz,protocol,slot):return
            item=dict(hz=int(hz),protocol=protocol,slot=slot+1,receiver=receiver,duration_seconds=duration)
            self.cfg.setdefault('slot_blacklist',[]).append(item)
            try:self.saveconfig()
            except Exception:
                self.cfg['slot_blacklist'].remove(item);LOG.exception('Falha ao salvar bloqueio de slot')
    def saveconfig(self,candidate=None):
        tmp=self.base/'config.json.tmp'
        tmp.write_text(json.dumps(self.cfg if candidate is None else candidate,indent=2)+'\n');os.chmod(tmp,0o640);tmp.replace(self.base/'config.json')
    def apply_candidate(self,candidate,restart=False,recheck=None):
        # Caller holds lock. Publish only after the atomic disk write succeeds.
        try:self.saveconfig(candidate)
        except OSError:raise ValueError('Não foi possível salvar a configuração.')
        self.recheck.update(self.state if recheck is None else recheck)
        if restart:
            self.restart_requested=True
            self.stop.set()
        self.cfg=candidate
    def next_receiver_id(self):
        # Never reuse IDs in existing recordings or RF history.
        with self.connect() as d:
            greatest=max(d.execute('SELECT COALESCE(MAX(receiver),0) FROM '+table).fetchone()[0] or 0 for table in ('recordings','hits'))
        return greatest+1
    def hitlog(self,i,h,floor):
        key=(i,round(h.hz/5000))
        now=time.monotonic()
        if now-self.lastlog.get(key,-1000)<30:return
        self.lastlog[key]=now
        if len(self.lastlog)>20000:self.lastlog={k:v for k,v in self.lastlog.items() if now-v<300}
        with self.connect() as d:
            d.execute('INSERT INTO hits(time,receiver,hz,width,snr,floor) VALUES(?,?,?,?,?,?)',(dt.datetime.now().astimezone().isoformat(),i,h.hz,h.width,h.snr,floor))
            d.execute('DELETE FROM hits WHERE id <= (SELECT id FROM hits ORDER BY id DESC LIMIT 1 OFFSET 10000)')
    def fm_allowed(self,r,hz):
        return bool(self.cfg['recording_enabled'] and 'fm' in recording_protocols_for_interval(r,hz) and any(abs(x-hz)<=2500 for x in self.cfg['authorized_fm_hz']))
    def worker(self,r0):
        scheduler=Scheduler();fm_discovery=FMDiscovery();watchdog=Watchdog()
        i=r0['id'];rng=np.random.default_rng(i);rate=self.cfg['sample_rate'];step=self.cfg['step_hz'];nfft=self.cfg['fft_size'];radio=None
        while not self.stop.is_set():
            try:
                with self.lock:
                    r=dict(next(x for x in self.cfg['receivers'] if x['id']==i));self.recheck.discard(i)
                mode=r.get('gain_mode','manual')
                smart=None;current_gain=None
                if not self.simulate:
                    radio=RTL(r['serial'],rate,r['ppm'],r['gain_db'],mode)
                    info=radio.gain_info();current_gain=info['current']
                    if mode=='smart':smart=SmartGain(r,info['steps'])
                self.update(i,gain_mode=mode,gain_current_db=current_gain,gain_next_db=None,gain_steps_db=info['steps'] if radio else [],tuner=info.get('tuner') if radio else None)
                receiver=r
                centers=window_plan(receiver,step)
                band_count=len(receiver_ranges(receiver))
                sweep=0
                while not self.stop.is_set():
                    sweep_start=time.monotonic();completed=0
                    for window_index,window in enumerate(centers,1):
                        r=active_receiver(receiver,window.lo,window.hi)
                        nominal=window.center
                        center=nominal+(10000 if sweep%2 else -10000)
                        if self.stop.is_set():break
                        with self.lock:
                            if i in self.recheck:break
                            paused=i in self.pause
                            if i in self.skip:self.skip.discard(i);continue
                        while paused and not self.stop.is_set():
                            self.update(i,status='pausado',tuning_center=None)
                            self.stop.wait(.25)
                            with self.lock:
                                paused=i in self.pause and i not in self.recheck
                        if self.stop.is_set():break
                        with self.lock:
                            if i in self.recheck:break
                        self.update(i,status='varrendo (simulado)' if self.simulate else 'varrendo',tuning_center=center,band_index=window.band,band_count=band_count,band_start_hz=window.lo,band_stop_hz=window.hi,frequency=None,error=None,protocol=None,hold_remaining=None,fm_backend=None,fm_tone=None,recordings_live=[],active_slots=[],channels=[])
                        if smart:
                            wanted=smart.desired(nominal)
                            if current_gain!=wanted:current_gain=radio.set_gain(wanted)
                        gain_next=None
                        for attempt in range(3 if smart else 1):
                            if radio:
                                radio.tune(center)
                                radio.read(max(16384,int(rate*self.cfg['settle_ms']/1000)//512*512))
                            sets=[];spectra=[];clip=0;sample_blocks=[]
                            fm_band=bool((self.cfg.get('automatic_fm_enabled') or r.get('recording_policy')=='record') and 'fm' in r['protocols'])
                            block_n=nfft*(64 if fm_band else 16)
                            for j in range(2):
                                if radio:z,c=radio.read(block_n);clip=max(clip,c)
                                else:
                                    z=(rng.normal(0,.03,block_n)+1j*rng.normal(0,.03,block_n))
                                    # Synthetic narrowband noise carrier; never actual audio.
                                    t=np.arange(len(z))/rate
                                    z+=.2*np.exp(2j*np.pi*(120000*t+1800*np.sin(2*np.pi*1300*t)/(2*np.pi*1300)))
                                sample_blocks.append(z);ps=spectrum(z,rate,nfft);spectra.append(ps)
                                h,floor=detect(ps,center,rate,r['start_hz'],r['stop_hz'],r.get('snr_db',self.cfg['snr_db']),self.cfg['min_width_hz'],self.cfg['max_width_hz'],step)
                                sets.append(h)
                            hits=[h for h in persistent(*sets) if not self.blocked(h.hz)]
                            if smart:
                                # 99.9% amplitude of I or Q; avoids isolated spikes.
                                zpeak=max(float(np.quantile(np.maximum(abs(z.real),abs(z.imag)),.999)) for z in sample_blocks)
                                gain_next=smart.observe(nominal,clip,zpeak,max((h.snr for h in hits),default=None))
                                if clip>.015 and gain_next<current_gain and attempt<2:
                                    current_gain=radio.set_gain(gain_next)
                                    continue
                            break
                        self.update(i,gain_mode=mode,gain_current_db=current_gain,gain_next_db=gain_next)
                        # Publish all measured values atomically; tuning_center is only the next tuning.
                        averaged=10*np.log10(np.maximum(np.mean(10**(np.array(spectra)/10),axis=0),1e-15))
                        plot=np.array([round(float(np.max(x)),1) for x in np.array_split(averaged,256)]).tolist()
                        completed+=1
                        watchdog.healthy()
                        self.update(i,usb_failures=0,center=center,window=window_index,window_count=len(centers),spectrum=plot,
                                    spectrum_rate=rate,measured_at=dt.datetime.now().astimezone().isoformat(),
                                    hits=[] if clip>0.015 else [vars(h) for h in hits[:12]],floor=floor,
                                    clip=round(clip,4),status='saturação — reduza ganho' if clip>0.015 else ('varrendo (simulado)' if self.simulate else 'varrendo'))
                        if clip>0.015:continue
                        with self.lock:
                            if i in self.recheck:break
                        for h in hits:
                            if not self.simulate:self.hitlog(i,h,floor)
                        if radio and self.cfg.get('multichannel_enabled',False):
                            def on_clipping(value):
                                if smart:
                                    smart.state(nominal).gain=current_gain
                                    desired=smart.observe(nominal,value,1.)
                                    self.update(i,gain_next_db=desired)
                            run_window(self,r,radio,center,hits,spectra,np.concatenate(sample_blocks),scheduler,fm_discovery,on_clipping=on_clipping)
                            # Do not fall into legacy exclusive-device decoding.
                            self.stop.wait(.02)
                            continue
                        # Explicit FM channels retain priority, followed by positive automatic NFM classification.
                        fm_hits=fm_candidates(self.cfg,r,center,spectra)
                        selected=None
                        if radio:
                            for hz,snr in fm_hits:
                                if self.blocked(hz) or time.monotonic()-self.fm_attempts.get((i,hz),-100)<3:continue
                                selected=hz;break
                        if selected is not None:
                            self.update(i,status='transferindo ao FM nativo',frequency=selected)
                            radio.close();radio=None
                            try:scan_fm(self,r,selected)
                            finally:self.fm_attempts[(i,selected)]=time.monotonic()
                            if self.stop.is_set():break
                            radio=RTL(r['serial'],rate,r['ppm'],r['gain_db'])
                            continue
                        handled=False
                        if radio and not any(authorized_match(self.cfg,r,h.hz) for h in hits):
                            candidates=fm_discovery.candidates(self.cfg,r,hits,
                                lambda hz:authorized_match(self.cfg,r,hz) is not None,
                                self.blocked,time.monotonic())
                            if candidates:
                                self.update(i,status='classificando FM/digital')
                                # Extend only occupied, eligible windows. Empty windows remain fast.
                                extra=max(int(rate*.20)//512*512,int(rate*self.cfg['scan_observation_ms']/1000-2*block_n)//512*512)
                                iq,c=radio.read(extra)
                                if c<=.015:
                                    for h in candidates:
                                        hz=int(round(h.hz/500)*500)
                                        positive,metrics=evidence(iq,rate,center,hz,h.width)
                                        if metrics.get('digital_pattern'):fm_discovery.mark_suspect(hz,time.monotonic())
                                        if h.snr<max(12,r.get('snr_db',self.cfg['snr_db'])) or not positive or not auto_fm_allowed(self.cfg,r,hz) or self.blocked(hz):continue
                                        with self.lock:
                                            if i in self.pause or i in self.skip or i in self.recheck:break
                                        LOG.info('RTL%d candidato FM automático %d Hz %s',i,hz,metrics)
                                        self.update(i,status='validando FM automático',frequency=hz)
                                        radio.close();radio=None
                                        try:voice=scan_fm(self,r,hz,automatic=True)
                                        finally:fm_discovery.finish_fm(self.cfg,hz,time.monotonic())
                                        if self.stop.is_set():break
                                        radio=RTL(r['serial'],rate,r['ppm'],r['gain_db'])
                                        handled=True
                                        break
                            if handled or self.stop.is_set():continue
                        for h in hits:
                            entry=authorized_match(self.cfg,r,h.hz)
                            if radio and entry and self.decoder['integrated']:
                                key=(i,entry['hz'])
                                if time.monotonic()-self.digital_attempts.get(key,-100)<8:continue
                                handled=True
                                self.update(i,status='transferindo ao decoder',frequency=entry['hz'])
                                radio.close();radio=None
                                try:
                                    if scan_voice(self,r,entry):fm_discovery.mark_digital(entry['hz'],time.monotonic())
                                finally:
                                    self.digital_attempts[key]=time.monotonic()
                                if self.stop.is_set():break
                                radio=RTL(r['serial'],rate,r['ppm'],r['gain_db'])
                                break
                        if radio and not handled and self.decoder['integrated']:
                            entry=scheduler.choose(self.cfg,r,hits,self.blocked,
                                lambda hz: authorized_match(self.cfg,r,hz) is not None,
                                lambda hz:self.fm_allowed(r,hz))
                            if entry is not None:
                                self.update(i,status='identificando digital: '+entry['mode'],frequency=entry['hz'])
                                radio.close();radio=None;voice=False
                                LOG.info('RTL%d candidato automático %d Hz motor=%s',i,entry['hz'],entry['mode'])
                                try:voice=scan_voice(self,r,entry)
                                finally:scheduler.finish(self.cfg,entry,voice)
                                if voice:fm_discovery.mark_digital(entry['hz'],time.monotonic())
                                if self.stop.is_set():break
                                radio=RTL(r['serial'],rate,r['ppm'],r['gain_db'])
                        self.stop.wait(.15 if self.simulate else .02)
                    with self.lock:
                        if i in self.recheck:break
                    sweep+=1
                    self.update(i,sweep_seconds=round(time.monotonic()-sweep_start,2),sweep_complete=completed==len(centers),sweeps=sweep)
            except Exception as e:
                if self.stop.is_set():
                    self.update(i,status='encerrando',error=None)
                    break
                LOG.exception('RTL %s',i);self.update(i,status='erro',error=str(e))
                # Release the failed reader before touching USB. Never reset while decoding.
                if radio:radio.close();radio=None
                if isinstance(e,IQReadError) and not self.simulate and not self.stop.is_set() and self.cfg.get('usb_watchdog_enabled',True):
                    should_reset=watchdog.fault()
                    self.update(i,usb_failures=watchdog.failures)
                    if should_reset:
                        self.update(i,status='recuperando USB',usb_reset_attempts=watchdog.attempts)
                        LOG.warning('RTL%d watchdog: reset USB individual serial=%s',i,r['serial'])
                        try:
                            node=run_reset(r['serial'])
                            watchdog.success()
                            self.update(i,usb_resets=watchdog.resets,usb_failures=0,
                                        last_usb_reset=dt.datetime.now().astimezone().isoformat(),error=None)
                            LOG.info('RTL%d watchdog: reset USB concluído (%s); reabrindo receptor',i,node)
                        except Exception as reset_error:
                            self.update(i,status='erro',error=f'Watchdog USB: {reset_error}')
                            LOG.warning('RTL%d watchdog: reset USB falhou: %s',i,reset_error)
                        self.stop.wait(3)
                self.stop.wait(5)
            finally:
                if radio:radio.close();radio=None
    def launch(self):
        for r in self.cfg['receivers']:
            t=threading.Thread(target=self.worker,args=(r,),daemon=True);t.start();self.threads.append(t)

def validate(c):
    defaults(c)
    validate_audio_gain(c)
    validate_afc(c)
    validate_receivers(c)
    validate_gain_config(c)
    if type(c.setdefault('multichannel_enabled',False)) is not bool:raise ValueError('multichannel_enabled deve ser booleano')
    if type(c.setdefault('max_channels_per_rtl',4)) is not int or not 1<=c['max_channels_per_rtl']<=4:raise ValueError('1 a 4 canais por RTL')
    for r in c['receivers']:
        n=r.get('max_channels',c['max_channels_per_rtl'])
        if type(n) is not int or not 1<=n<=4:raise ValueError('1 a 4 canais por RTL')
    slots=c.setdefault('slot_blacklist',[])
    if not isinstance(slots,list) or any(not isinstance(b,dict) or type(b.get('hz')) is not int or not 24000000<=b['hz']<=1800000000 or b.get('protocol') not in ('dmr','p25p2') or b.get('slot') not in (1,2) for b in slots):raise ValueError('Bloqueio de slot inválido')
    if type(c.setdefault('usb_watchdog_enabled',True)) is not bool:raise ValueError('usb_watchdog_enabled deve ser true ou false')
    limit=c.setdefault('continuous_limit_seconds',180)
    if type(limit) not in (int,float) or not float(limit).is_integer() or not (limit==0 or 30<=limit<=1200):
        raise ValueError('Limite contínuo: 0 (desligado) ou 30–1200 segundos inteiros')
    validate_fm_auto(c)
    validate_digital(c)
    validate_auto(c)
    ids=[r['id'] for r in c['receivers']];serials=[r['serial'] for r in c['receivers']]
    if len(set(ids))!=len(ids) or len(set(serials))!=len(serials):raise ValueError('IDs e seriais devem ser únicos')
    if c['sample_rate']!=2400000 or not 1<=c['step_hz']<=2000000:raise ValueError('sample rate fixo 2.4 MS/s e passo até 2 MHz')
    if not 1<=c['hold_seconds']<=60 or not 3<=c['snr_db']<=30:raise ValueError('hold/SNR inválidos')
    if not all(3<=r.get('snr_db',c['snr_db'])<=30 for r in c['receivers']):raise ValueError('SNR individual inválido')
    if c.get('fm_backend','rtl_fm') not in ('rtl_fm','dsd-neo'):raise ValueError('Motor FM inválido')
    if c['recording_enabled']:
        if not c['authorized_fm_hz']:raise ValueError('Cadastre frequências FM autorizadas antes de habilitar gravação')
        if any(type(hz) is not int or not any('fm' in recording_protocols_for_interval(r,hz) for r in c['receivers']) for hz in c['authorized_fm_hz']):raise ValueError('Frequência FM autorizada fora das faixas configuradas')
    if c['recording_enabled'] or c.get('automatic_fm_enabled') or has_recording_mode(c,{'fm'}):
        import webrtcvad
        if not shutil.which('rtl_fm'):raise ValueError('rtl_fm ausente; instale rtl-sdr')

def handler(app,password,listener_file=accounts.FILE,on_restart=None):
    class H(BaseHTTPRequestHandler):
        def auth(self):
            self.role=accounts.authenticate(self.headers.get('Authorization',''),password,listener_file)
            if self.role:return True
            self.send_response(401);self.send_header('WWW-Authenticate','Basic realm="SmartScanner"');self.send_header('Cache-Control','no-store');self.end_headers();return False
        def reply(self,body,ctype='application/json',code=200):
            if isinstance(body,(dict,list)):body=json.dumps(body).encode()
            if isinstance(body,str):body=body.encode()
            self.send_response(code);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(body)
        def do_GET(self):
            if not self.auth():return
            p=urlparse(self.path).path
            if p=='/':return self.reply((ROOT/'web/index.html').read_bytes(),'text/html; charset=utf-8')
            if p=='/api/me':return self.reply({'role':self.role})
            if p=='/api/recordings':
                try:
                    q=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                    freq=q.get('frequency',[''])[0].strip()
                    hz=archive.parse_frequency(freq) if freq else None
                    page=int(q.get('page',['1'])[0])
                    if not 1<=page<=1000000:raise ValueError('Página inválida.')
                    value=q.get('snapshot',[''])[0]
                    snapshot=int(value) if value else None
                    if snapshot is not None and not 0<=snapshot<=2**63-1:raise ValueError('Snapshot inválido.')
                    with app.connect() as d:return self.reply(archive.record_page(d,hz,page,snapshot))
                except (ValueError,TypeError) as e:return self.reply({'error':str(e)},code=400)
            if p in ('/api/status','/api/hits','/api/devices') and self.role!='admin':
                return self.reply({'error':'Acesso restrito ao administrador'},code=403)
            if p=='/api/devices':
                devices=inventory()
                with app.lock:
                    configured={r['serial']:r['id'] for r in app.cfg['receivers']}
                return self.reply([dict(d,configured_id=configured.get(d['serial']),unique=bool(d['serial']) and sum(x['serial']==d['serial'] for x in devices)==1) for d in devices])
            if p=='/api/status':
                with app.connect() as d:names={str(r[0]):r[1] for r in d.execute('SELECT channel_hz,name FROM frequency_names')}
                with app.lock:return self.reply({'simulation':app.simulate,'receivers':list(app.state.values()),'config':app.cfg,'paused':list(app.pause),'decoder':app.decoder,'disk_free_bytes':shutil.disk_usage(app.base).free,'frequency_names':names,'cpu_load':round(app.cpu_load,1),'authorization_revision':authorization_revision(app.cfg),'range_edit_revision':range_edit_revision(app.cfg),'restart_requested':app.restart_requested})
            if p=='/api/hits':
                with app.connect() as d:return self.reply([dict(x) for x in d.execute('SELECT * FROM hits ORDER BY id DESC LIMIT 200')])
            if p.startswith('/audio/'):
                try:
                    rid=int(p.split('/')[-1])
                    with app.connect() as d:r=d.execute('SELECT path FROM recordings WHERE id=?',(rid,)).fetchone()
                    if not r:raise ValueError()
                    path=(app.base/r['path']).resolve()
                    if not path.is_relative_to(app.recorddir.resolve()) or not path.is_file():raise ValueError()
                    with path.open('rb') as f:
                        self.send_response(200);self.send_header('Content-Type','audio/wav');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(os.fstat(f.fileno()).st_size));self.end_headers()
                        while block:=f.read(65536):self.wfile.write(block)
                    return
                except (ValueError,OSError):return self.reply({'error':'arquivo indisponível'},code=404)
            self.reply({'error':'não encontrado'},code=404)
        def do_POST(self):
            if not self.auth():return
            if self.role!='admin':return self.reply({'error':'Acesso restrito ao administrador'},code=403)
            if urlparse(self.path).path!='/api/action':return self.reply({'error':'não encontrado'},code=404)
            if self.headers.get('Content-Type','').split(';')[0]!='application/json':return self.reply({'error':'JSON obrigatório'},code=415)
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=131072:raise ValueError('tamanho inválido')
                data=json.loads(self.rfile.read(n));action=data['action']
                with app.lock:
                    if app.restart_requested:raise ValueError('Serviço reiniciando. Aguarde.')
                    if action in ('frequency_name','tg_name'):
                        with app.connect() as d:archive.set_name(d,data)
                    elif action in ('bands','add_receiver','remove_receiver'):
                        topology=action!='bands'
                        candidate=receiver_candidate(app.cfg,data,inventory() if action=='add_receiver' else (),app.next_receiver_id() if topology else None)
                        validate(candidate)
                        affected=None if topology or authorization_revision(candidate)!=authorization_revision(app.cfg) else {data['id']}
                        app.apply_candidate(candidate,restart=topology,recheck=affected)
                    elif action=='authorizations':
                        candidate=authorization_candidate(app.cfg,data)
                        validate(candidate)
                        app.apply_candidate(candidate)
                    elif action in ('pause','resume','skip','settings'):
                        i=int(data['id']);r=next(x for x in app.cfg['receivers'] if x['id']==i)
                        if action=='pause':app.pause.add(i)
                        elif action=='resume':app.pause.discard(i)
                        elif action=='skip':app.skip.add(i)
                        else:
                            ppm=int(data['ppm']);gain=float(data['gain_db'])
                            if not -200<=ppm<=200 or not 0<=gain<=50:raise ValueError('PPM ou ganho fora da faixa')
                            snr=float(data.get('snr_db',r.get('snr_db',app.cfg['snr_db'])))
                            if not 3<=snr<=30:raise ValueError('SNR fora da faixa (3–30 dB)')
                            n=int(data.get('max_channels',r.get('max_channels',app.cfg['max_channels_per_rtl'])))
                            if not 1<=n<=4:raise ValueError('Máximo 1–4 canais por RTL')
                            candidate=dict(r,ppm=ppm,gain_db=gain,snr_db=snr,max_channels=n,
                                           gain_mode=data.get('gain_mode',r.get('gain_mode','manual')),
                                           gain_min_db=float(data.get('gain_min_db',r.get('gain_min_db',15))),
                                           gain_max_db=float(data.get('gain_max_db',r.get('gain_max_db',45))))
                            validate_receiver_gain(candidate)
                            if candidate['gain_mode']!='manual' and not app.cfg.get('multichannel_enabled',False):
                                raise ValueError('Ative o modo multicanal antes de usar AGC RF')
                            previous=dict(r);r.clear();r.update(candidate)
                            try:app.saveconfig()
                            except OSError:
                                r.clear();r.update(previous);raise ValueError('Não foi possível salvar o ganho RF')
                            app.recheck.add(i)
                    elif action=='multichannel':
                        enabled=data['enabled']
                        if type(enabled) is not bool:raise ValueError('Modo inválido')
                        if not enabled and any(r.get('gain_mode','manual')!='manual' for r in app.cfg['receivers']):raise ValueError('Selecione ganho manual nos RTL antes de voltar ao modo clássico')
                        app.cfg['multichannel_enabled']=enabled
                        app.recheck.update(x['id'] for x in app.cfg['receivers']);app.saveconfig()
                    elif action=='unblock_slot':
                        i=int(data['index'])
                        if not 0<=i<len(app.cfg['slot_blacklist']):raise ValueError('Índice inválido')
                        app.cfg['slot_blacklist'].pop(i);app.saveconfig()
                    elif action=='audio_gain':
                        raw=data['gains']
                        if not isinstance(raw,dict) or set(raw)!=set(DEFAULT_GAINS):
                            raise ValueError('Informe o ganho dos cinco protocolos digitais')
                        candidate=validate_audio_gain({'digital_audio_gain_db':raw})
                        previous=app.cfg['digital_audio_gain_db']
                        app.cfg['digital_audio_gain_db']=candidate
                        try:app.saveconfig()
                        except OSError:
                            app.cfg['digital_audio_gain_db']=previous
                            raise ValueError('Não foi possível salvar o ganho de áudio')
                    elif action=='timing':
                        changes={k:float(data[k]) for k in ('settle_ms','scan_observation_ms','automatic_probe_seconds','automatic_fm_probe_seconds')}
                        if 'continuous_limit_seconds' in data:
                            changes['continuous_limit_seconds']=float(data['continuous_limit_seconds'])
                        candidate=dict(app.cfg,**changes);validate(candidate)
                        app.cfg.update(changes);app.saveconfig()
                    elif action=='block':
                        hz=int(data['hz'])
                        if not 24000000<=hz<=1800000000:raise ValueError('frequência inválida')
                        item={'start_hz':hz-3000,'stop_hz':hz+3000}
                        if item not in app.cfg['blacklist']:app.cfg['blacklist'].append(item)
                        app.saveconfig()
                    elif action=='unblock':
                        i=int(data['index'])
                        if not 0<=i<len(app.cfg['blacklist']):raise ValueError('índice inválido')
                        app.cfg['blacklist'].pop(i);app.saveconfig()
                    else:raise ValueError('ação desconhecida')
                restart=action in ('add_receiver','remove_receiver')
                try:self.reply({'ok':True,'restart':restart})
                finally:
                    if restart and on_restart:threading.Thread(target=on_restart,daemon=True).start()
            except AuthorizationConflict as e:self.reply({'error':str(e),'conflicts':e.conflicts,'confirm_conflicts':e.token},code=400)
            except (ValueError,KeyError,TypeError,StopIteration,IndexError) as e:self.reply({'error':str(e)},code=400)
        def log_message(self,*a):pass
    return H

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',default='/opt/sdr-smartscanner/data');p.add_argument('--simulate',action='store_true');p.add_argument('--port',type=int);p.add_argument('--check',action='store_true');a=p.parse_args()
    base=pathlib.Path(a.data).resolve();config=base/'config.json';cfg=json.loads((config if config.exists() else ROOT/'config.json').read_text());validate(cfg)
    if a.check:print('Configuração válida');return
    password=os.getenv('SMARTSCANNER_PASSWORD','')
    if not password and (not a.simulate or cfg['bind'] not in ('127.0.0.1','::1','localhost')):raise SystemExit('Senha obrigatória para acesso externo; prefira túnel SSH.')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    app=App(cfg,base,a.simulate)
    server=ThreadingHTTPServer((cfg['bind'],a.port or cfg['port']),handler(app,password,on_restart=lambda:server.shutdown()))
    app.launch();LOG.info('HTTP na porta %s; simulação=%s',server.server_port,a.simulate)
    def terminate(signum,frame):
        # Avoid server.shutdown() from the very thread running serve_forever().
        app.stop.set()
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,terminate)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:
        app.stop.set();server.server_close()
        deadline=time.monotonic()+8
        for thread in app.threads:
            thread.join(max(0,deadline-time.monotonic()))
        if any(thread.is_alive() for thread in app.threads):
            LOG.warning('Encerramento: ainda há receptores aguardando finalização')
    if app.restart_requested:
        LOG.info('Topologia RTL alterada. Reiniciando pelo systemd (status 75).')
        raise SystemExit(75)
if __name__=='__main__':main()
