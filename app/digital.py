"""Opt-in experimental clear digital voice bridge (pinned DSD-neo patch)."""
from receiver_ranges import receiver_ranges, contains, contains_interval, recording_protocols_for_interval
from decoder_paths import decoder_bin
import datetime as dt
import json
import os
import selectors
import signal
import subprocess
import tempfile
import time
import wave
import shutil
import logging
from auto_digital import entry_valid
from audio_gain import normalize_wav, DEFAULT_GAINS
from archive import MIN_RECORDING_SECONDS

PROTOCOLS = {'dmr', 'p25', 'p25p2', 'nxdn', 'tetra'}
MODES = {'auto':'-fa','dmr':'-fs','p25':'-f1','p25p2':'-f2','nxdn':'-fa','tetra':'-fT'}
RATE=8000

ACCESS = {'dmr':(1,0,15,'color_codes'), 'tetra':(1,0,63,'color_codes'),
          'p25':(2,1,4094,'nacs'), 'p25p2':(2,1,4094,'nacs'), 'nxdn':(3,0,63,'rans')}
VARIANTS = {'dmr':{2,3,4,5},'p25':{1},'p25p2':{1},'nxdn':{6,7,8},'tetra':{9}}

def parse_record(line):
    """SS1 audio remains valid; SS2 adds checked metadata from the same frame."""
    try:
        parts=line.decode('ascii').split()
        if len(parts) not in (6,11):return None
        magic,proto,slot,epoch,count=parts[:5]
        slot,epoch,count=int(slot),int(epoch),int(count)
        if proto not in PROTOCOLS or slot not in (0,1) or not 0<epoch<2**64:return None
        if count!=(240 if proto=='tetra' else 160) or len(parts[-1])!=count*4:return None
        pcm=bytes.fromhex(parts[-1])
        meta={}
        if magic=='SS2' and len(parts)==11:
            kind,code,variant,tg,source=map(int,parts[5:10])
            expected,lo,hi,field=ACCESS[proto]
            if kind==expected and lo<=code<=hi:meta[field]=[code]
            if variant in VARIANTS[proto] and 0<tg<2**32:
                meta['talkgroups']=[tg];meta['tg_variants']=[variant]
            if 0<source<2**64:meta['source_ids']=[str(source)]
            if proto in ('dmr','p25p2'):meta['slots']=[slot+1]
        elif magic!='SS1' or len(parts)!=6:return None
        return proto,slot,epoch,pcm,meta
    except (ValueError,UnicodeError):
        return None

def parse_frame(line):
    record=parse_record(line)
    return record[:4] if record else None

def merge_metadata(target, observed):
    for field,values in observed.items():
        dest=target.setdefault(field,[])
        for v in values:
            if v not in dest and len(dest)<64:dest.append(v)

def authorized_match(cfg,r,hz):
    if not cfg.get('digital_enabled',False):return None
    choices=[a for a in cfg.get('digital_authorized',[]) if contains(r,a['hz'])
             and abs(a['hz']-hz)<=2500 and (recording_protocols_for_interval(r,a['hz'])&PROTOCOLS if a['mode']=='auto' else a['mode'] in recording_protocols_for_interval(r,a['hz']))]
    return min(choices,key=lambda a:abs(a['hz']-hz),default=None)

def validate_digital(cfg):
    entries=cfg.get('digital_authorized',[])
    if not isinstance(entries,list):raise ValueError('digital_authorized deve ser lista')
    seen=set()
    for a in entries:
        hz=a['hz'];mode=a['mode']
        if type(hz) is not int or not 1<=hz<=1800000000 or mode not in MODES or hz in seen:
            raise ValueError('Frequência digital autorizada inválida ou duplicada')
        seen.add(hz)
        if not any((recording_protocols_for_interval(r,hz)&PROTOCOLS if mode=='auto' else mode in recording_protocols_for_interval(r,hz)) for r in cfg['receivers']):
            raise ValueError(f'Digital {hz/1e6:g} MHz ({mode.upper()}): frequência ou protocolo fora das faixas configuradas')
    if cfg.get('digital_enabled',False) and not entries:raise ValueError('Autorize frequências digitais próprias primeiro')

class Segment:
    """Keep only explicitly checked voice samples. Separate protocol, slot and call epoch."""
    def __init__(self,folder,hz,proto,slot,epoch,rid,stamp,max_gain_db=0):
        folder.mkdir(parents=True,exist_ok=True)
        self.path=folder/f'{hz}_{proto}_{stamp:%d%m%y_%H%M%S}_rtl{rid}_s{slot+1}_{stamp.microsecond:06d}_{epoch}.wav'
        self.part=self.path.with_suffix('.part')
        self.file=wave.open(str(self.part),'wb')
        self.file.setnchannels(1);self.file.setsampwidth(2);self.file.setframerate(RATE)
        self.count=0;self.stamp=stamp;self.metadata={};self.max_gain_db=max_gain_db
    def add(self,data):
        self.file.writeframesraw(data);self.count+=len(data)//2
    def finish(self,min_frames=MIN_RECORDING_SECONDS*RATE):
        self.file.close()
        if self.count<min_frames:
            self.part.unlink(missing_ok=True);return False
        gain=normalize_wav(self.part,self.max_gain_db)
        if gain: self.metadata['audio_gain_db']=gain
        self.part.replace(self.path);return True

def live_segments(segments,seen,now):
    """Actual audio accumulated in currently open WAV segments, not elapsed hold."""
    return [{'protocol':k[0],'slot':k[1]+1 if k[0] in ('dmr','p25p2') else None,
             'seconds':round(seg.count/RATE,2),
             'speaking':now-seen.get(k,now)<.5}
            for k,seg in sorted(segments.items())]

def scan_voice(app,r,entry,input_spec=None):
    """Caller releases RTL first. The decoder is sole owner until this returns."""
    i=r['id'];hz=entry['hz'];mode=entry['mode'];exe=decoder_bin(app.base.parent)/'dsd-neo-smartscanner'
    meta_exe=exe.with_name('dsd-neo-smartscanner-meta')
    if meta_exe.is_file():exe=meta_exe
    hold=float(app.cfg['hold_seconds']);probe=float(app.cfg.get('automatic_probe_seconds',4)) if entry.get('automatic') else 6.0
    limit=float(app.cfg.get('continuous_limit_seconds',180))
    limit_samples=int(limit*RATE) if limit else 0
    limit_key=None
    suppressed=set()
    # A strict floor, never delete recordings automatically.
    if shutil.disk_usage(app.base).free<512*1024**2:
        app.update(i,status='disco cheio — gravação suspensa');return False
    if not exe.is_file():app.update(i,status='motor digital experimental ausente');return False
    readfd,writefd=os.pipe();p=None;selector=selectors.DefaultSelector()
    segments={};segment_last={};pending={};last=None;valid=False;buffer=b''
    start=time.monotonic()
    env=os.environ.copy();env['SMARTSCANNER_FRAME_FD']=str(writefd)
    # DSD internal AGC treats 0 as auto; set as configured; use explicit USB serial.
    bw=72 if mode=='tetra' else 48
    args=[str(exe),'--frontend','none',MODES[mode],'-i',
          input_spec or f"rtl:serial={r['serial']}:{hz}:{r['gain_db']:.0f}:{r['ppm']}:{bw}:0:2",'-o','null','-V','3','-z','2']
    def publish(key):
        seg=segments.pop(key,None);segment_last.pop(key,None)
        if seg is None:return False
        proto,slot,epoch=key
        try:
            if seg.finish():
                if not app.publish_recording(seg.stamp.isoformat(),i,hz,proto,str(seg.path.relative_to(app.base)),seg.count/RATE,json.dumps(seg.metadata)):return False
                if key==limit_key and not (input_spec and proto in ('dmr','p25p2')):app.auto_block(i,hz,proto,seg.count/RATE)
                return True
        except Exception:
            logging.getLogger('scanner').exception('Falha ao publicar segmento digital RTL %s (%s)',i,seg.path.name)
        return False
    try:
        with tempfile.TemporaryDirectory(prefix='digital-',dir=app.base) as wd:
            # Empty HOME prevents loading unrelated user settings; no keys supplied.
            env['HOME']=wd;env['XDG_CONFIG_HOME']=wd
            p=subprocess.Popen(args,cwd=wd,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL,pass_fds=(writefd,))
            os.close(writefd);writefd=None;os.set_blocking(readfd,False);selector.register(readfd,selectors.EVENT_READ)
            while not app.stop.is_set():
                now=time.monotonic()
                # Close each recording after its own activity; do not reset the channel-wide hold.
                for old,seen in list(segment_last.items()):
                    if now-seen>=2.0:publish(old)
                app.update(i,active_slots=sorted({k[1]+1 for k in segments if k[0] in ('dmr','p25p2')}),
                           recordings_live=live_segments(segments,segment_last,now))
                for old,(seen,_,_) in list(pending.items()):
                    if now-seen>=1.0:pending.pop(old,None)
                with app.lock:
                    if i in app.skip:app.skip.discard(i);break
                    if i in app.pause or i in app.recheck:break
                if app.blocked(hz):break
                if entry.get('automatic'):
                    if not entry_valid(app.cfg,r,entry):break
                elif authorized_match(app.cfg,r,hz)!=entry:break
                if p.poll() is not None:
                    logging.getLogger('scanner').warning('Ponte digital RTL %s: processo encerrou com código %s',i,p.returncode)
                    break
                if last is None and now-start>=probe:break
                if last is not None and now-last>=hold:break
                if now-start>1800 or shutil.disk_usage(app.base).free<512*1024**2:break
                app.update(i,status='validando digital' if last is None else 'gravando digital' if now-last<.5 else 'hold digital',
                           frequency=hz,hold_remaining=None if last is None else round(max(0,hold-(now-last)),1))
                if not selector.select(.15):continue
                chunk=os.read(readfd,16384)
                if not chunk:break
                buffer+=chunk
                if len(buffer)>65536:break
                while b'\n' in buffer:
                    line,buffer=buffer.split(b'\n',1)
                    frame=parse_record(line)
                    if not frame:continue
                    proto,slot,epoch,data,meta=frame
                    if proto not in r['protocols'] or (mode!='auto' and proto!=mode):continue
                    if entry.get('automatic') and proto not in entry['protocols']:continue
                    key=(proto,slot,epoch);now=time.monotonic()
                    if ((proto,slot) in suppressed or
                            (hasattr(app,'slot_blocked') and app.slot_blocked(hz,proto,slot))):continue
                    # A new call on a slot closes the previous call immediately, even if the channel stays busy.
                    for old in list(segments):
                        if old[1]==slot and old!=key:publish(old)
                    for old in list(pending):
                        if old[1]==slot and old!=key:pending.pop(old,None)
                    if key not in segments:
                        t0,frames,observed=pending.get(key,(now,[],{}))
                        if now-t0>1: t0,frames,observed=now,[],{}
                        frames.append(data);merge_metadata(observed,meta);pending[key]=(t0,frames,observed)
                        # 100 ms of corroborating decoded audio, not a raw carrier.
                        if sum(map(len,frames))<1600:continue
                        stamp=dt.datetime.now().astimezone()
                        seg=Segment(app.recorddir/stamp.strftime('%Y-%m-%d')/proto,hz,proto,slot,epoch,i,stamp,app.cfg.get('digital_audio_gain_db',DEFAULT_GAINS).get(proto,0))
                        segments[key]=seg;seg.metadata=observed
                        for f in frames:seg.add(f[:max(0,2*(limit_samples-seg.count))] if limit_samples else f)
                        pending.pop(key,None)
                    else:
                        seg=segments[key]
                        seg.add(data[:max(0,2*(limit_samples-seg.count))] if limit_samples else data)
                        merge_metadata(seg.metadata,meta)
                    segment_last[key]=now;last=now;valid=True
                    app.update(i,protocol=proto,frequency=hz,active_slots=sorted({k[1]+1 for k in segments if k[0] in ('dmr','p25p2')}))
                    # Never sum distinct call epochs, slots or protocols.
                    if limit_samples and segments[key].count>=limit_samples:
                        segments[key].metadata['continuous_limit_seconds']=limit
                        limit_key=key
                        if input_spec and proto in ('dmr','p25p2'):
                            suppressed.add((proto,slot));published=publish(key);limit_key=None
                            if published and hasattr(app,'block_slot'):app.block_slot(i,hz,proto,slot,limit)
                            continue
                        break
                if limit_key is not None:break
    finally:
        if p is not None and p.poll() is None:
            p.send_signal(signal.SIGINT)
            try:p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill();p.wait()
        selector.close()
        if writefd is not None:os.close(writefd)
        os.close(readfd)
        for key in list(segments):publish(key)
        app.update(i,recordings_live=[],active_slots=[])
    return valid
