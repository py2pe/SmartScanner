"""Experimental FM path using native rtl_fm, on explicit channels and positively classified authorized FM ranges."""
from receiver_ranges import receiver_ranges, contains, contains_interval, recording_protocols_for_interval
from decoder_paths import decoder_bin
import datetime as dt
import logging
import json
import re
import tempfile
import os
import pathlib
import selectors
import shutil
import signal
import subprocess
import time
import wave
from collections import deque
from fm_discovery import allowed as auto_fm_allowed
from archive import MIN_RECORDING_SECONDS
import numpy as np
from scipy import signal as dsp_signal

RATE = 48000
FRAME = 1920
LOG = logging.getLogger('scanner')

def fm_candidates(cfg, r, center, spectra):
    """Check the named test channel directly, without the generic width filter."""
    if not cfg.get('recording_enabled') or 'fm' not in r['protocols']:
        return []
    rate = cfg['sample_rate']
    step = cfg['step_hz']
    threshold = r.get('snr_db', cfg['snr_db'])
    f = center + (np.arange(len(spectra[0])) - len(spectra[0])//2)*rate/len(spectra[0])
    usable = (abs(f-center)>3500)&(abs(f-center)<=step/2+50000)
    result = []
    for hz in cfg['authorized_fm_hz']:
        if 'fm' not in recording_protocols_for_interval(r,hz) or abs(hz-center)>step/2+50000:
            continue
        band = usable & (abs(f-hz)<=4500)
        if not band.any():
            continue
        levels = [float(np.max(ps[band])-np.median(ps[usable])) for ps in spectra]
        if min(levels)>=threshold:
            result.append((hz,min(levels)))
    return sorted(result,key=lambda x:-x[1])

class VoiceGate:
    def __init__(self):
        import webrtcvad
        self.vad=webrtcvad.Vad(3)
        self.sos=dsp_signal.butter(4,[300,3400],fs=RATE,btype='bandpass',output='sos')
        self.zi=np.zeros((len(self.sos),2))
    def process(self, data):
        x=np.frombuffer(data,dtype='<i2').astype(np.float64)
        y,self.zi=dsp_signal.sosfilt(self.sos,x,zi=self.zi)
        rms=float(np.sqrt(np.mean(y*y)))
        # Hiss is broadband; do not amplify very quiet carrier/noise into speech.
        wide=float(np.sqrt(np.mean(x*x)))
        gain=min(10.,2000/max(rms,1.))
        pcm=np.clip(y*gain,-28000,28000).astype('<i2').tobytes()
        voice=bool(rms>=5 and rms>=.32*wide and self.vad.is_speech(pcm,RATE))
        return voice,pcm

def tone_from_line(line):
    m=re.search(r'Received tone: (none|CTCSS [0-9]{2,3}\.[0-9] Hz|DCS D[0-7]{3}[NI](?: / D[0-7]{3}[NI])?)\s*$',line)
    return m.group(1) if m else None

def scan_fm(app,r,hz,automatic=False,input_spec=None):
    if app.blocked(hz) or not (auto_fm_allowed(app.cfg,r,hz) if automatic else app.fm_allowed(r,hz)):return False
    i=r['id']
    backend='dsd-neo' if input_spec else app.cfg.get('fm_backend','rtl_fm')
    if shutil.disk_usage(app.base).free<512*1024**2:
        return False
    gate=VoiceGate()
    wd=None; env=None
    if backend=='dsd-neo':
        exe=decoder_bin(app.base.parent)/'dsd-neo'
        if not exe.is_file():
            LOG.warning('DSD-neo original ausente; selecione rtl_fm')
            return False
        wd=tempfile.TemporaryDirectory(prefix='fm-dsd-',dir=app.base)
        env=os.environ.copy()
        env.update(HOME=wd.name,XDG_CONFIG_HOME=wd.name)
        env.pop('SMARTSCANNER_FRAME_FD',None)
        args=[str(exe),'--frontend','none','-fA','-i',
              input_spec or f"rtl:serial={r['serial']}:{hz}:{max(.9,r['gain_db']):.0f}:{r['ppm']}:48:0:2",
              '--nfm-bandwidth-hz','16000','--squelch','auto+9','-n','0','-o','-']
    else:
        exe=shutil.which('rtl_fm')
        if not exe:
            LOG.warning('rtl_fm ausente; instale rtl-sdr')
            return False
        args=[exe,'-d',r['serial'],'-f',str(hz),'-M','fm','-s',str(RATE),
              '-g',str(max(.9,r['gain_db'])),'-p',str(r['ppm']),'-']
    probe=max(6. if backend=='dsd-neo' else 4.,float(app.cfg['probe_seconds']))
    if automatic:probe=float(app.cfg.get('automatic_fm_probe_seconds',3))
    hold=float(app.cfg['hold_seconds'])
    limit=float(app.cfg.get('continuous_limit_seconds',180))
    limit_bytes=int(limit*RATE)*2 if limit else 0
    limit_hit=False
    p=None; raw=None; part=None; path=None; stamp=None; last=None; last_bytes=0
    buf=b''; pending=deque(maxlen=15); count=0; selector=selectors.DefaultSelector()
    start=time.monotonic()
    tone=None; tones=set(); linebuf=b''
    try:
        p=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE if backend=='dsd-neo' else subprocess.DEVNULL,
                           cwd=wd.name if wd else None,env=env)
        os.set_blocking(p.stdout.fileno(),False)
        selector.register(p.stdout,selectors.EVENT_READ,'audio')
        if p.stderr:
            os.set_blocking(p.stderr.fileno(),False)
            selector.register(p.stderr,selectors.EVENT_READ,'log')
        LOG.info('RTL%d FM %d Hz motor=%s',i,hz,backend)
        while not app.stop.is_set():
            now=time.monotonic()
            with app.lock:
                if i in app.skip:app.skip.discard(i);break
                if i in app.pause or i in app.recheck:break
            if app.blocked(hz) or not (auto_fm_allowed(app.cfg,r,hz) if automatic else app.fm_allowed(r,hz)):break
            if last is None and now-start>=probe:break
            if last is not None and now-last>=hold:break
            if now-start>=1800 or shutil.disk_usage(app.base).free<512*1024**2:break
            app.update(i,status='validando FM' if last is None else 'gravando FM' if now-last<.5 else 'hold FM',
                       frequency=hz,protocol='fm',fm_backend=backend,fm_tone=tone,recordings_live=[] if last is None else [{'protocol':'fm','slot':None,'seconds':round(last_bytes/(RATE*2),2),'speaking':now-last<.5}],hold_remaining=None if last is None else round(max(0,hold-(now-last)),1))
            events=selector.select(.15)
            if not events:
                if p.poll() is not None:break
                continue
            # Consume stderr first; these are validated received-tone notices, not a protocol test.
            data=None;eof=False
            for key,_ in sorted(events,key=lambda pair:pair[0].data!='log'):
                try:chunk=os.read(key.fd,16384)
                except BlockingIOError:continue
                if key.data=='log':
                    if not chunk:
                        selector.unregister(key.fileobj);continue
                    linebuf+=chunk
                    while b'\n' in linebuf:
                        line,linebuf=linebuf.split(b'\n',1)
                        observed=tone_from_line(line.decode('utf-8',errors='replace').strip())
                        if observed is not None:
                            tone=None if observed=='none' else observed
                            if raw is not None and tone and last is not None and time.monotonic()-last<1:
                                tones.add(tone)
                    if len(linebuf)>8192:linebuf=b''
                elif not chunk:eof=True
                else:data=chunk
            if eof:break
            if data is None:continue
            buf+=data
            while len(buf)>=FRAME:
                frame,buf=buf[:FRAME],buf[FRAME:]
                speech,pcm=gate.process(frame)
                if backend=='dsd-neo':pcm=frame
                now=time.monotonic()
                count=min(10,count+1) if speech else max(0,count-1)
                if raw is None:
                    pending.append(pcm)
                    if count<(8 if automatic else 5):continue
                    stamp=dt.datetime.now().astimezone()
                    folder=app.recorddir/stamp.strftime('%Y-%m-%d')/'fm'
                    folder.mkdir(parents=True,exist_ok=True)
                    path=folder/f'{hz}_fm_{stamp:%d%m%y_%H%M%S}_rtl{i}_{stamp.microsecond:06d}.wav'
                    part=path.with_suffix('.part')
                    raw=part.open('wb')
                    for f in pending:raw.write(f)
                    pending.clear()
                    last=now;last_bytes=raw.tell()
                    if tone:tones.add(tone)
                else:
                    # Do not add broadband hiss during hold; preserve timing between replies.
                    if speech:
                        last=now
                        if tone:tones.add(tone)
                    raw.write(pcm if speech or now-last<.2 else bytes(FRAME))
                    if speech:last_bytes=raw.tell()
                # Count the actual WAV timeline from the first confirmed voice.
                # Ordinary hold silence alone cannot trigger an automatic block.
                if speech and limit_bytes and last_bytes>=limit_bytes:
                    last_bytes=limit_bytes
                    limit_hit=True
                    break
            if limit_hit:break
    finally:
        selector.close()
        if p is not None:
            if p.poll() is None:
                p.send_signal(signal.SIGINT)
                try:p.wait(timeout=2)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            p.stdout.close()
            if p.stderr:p.stderr.close()
        if wd:wd.cleanup()
        if raw is not None:
            raw.close()
            if last_bytes>=MIN_RECORDING_SECONDS*RATE*2:
                tmp=path.with_suffix('.tmp')
                with part.open('rb') as src,wave.open(str(tmp),'wb') as w:
                    w.setnchannels(1);w.setsampwidth(2);w.setframerate(RATE)
                    remaining=last_bytes
                    while remaining:
                        block=src.read(min(remaining,65536))
                        if not block:break
                        w.writeframesraw(block);remaining-=len(block)
                tmp.replace(path)
                published=app.publish_recording(stamp.isoformat(),i,hz,'fm',str(path.relative_to(app.base)),last_bytes/(RATE*2),
                                      json.dumps({'fm_backend':backend,'observed_tones':sorted(tones),**({'automatic':True} if automatic else {}),
                                                  **({'continuous_limit_seconds':limit} if limit_hit else {})}))
                if published and limit_hit:app.auto_block(i,hz,'fm',last_bytes/(RATE*2))
            part.unlink(missing_ok=True)
        app.update(i,recordings_live=[],active_slots=[])
    return last is not None
