#!/usr/bin/env python3
"""Offline, isolated end-to-end check of real DSD-neo bridge and four-carrier DSP.
No USB access; no writes to the installed database/configuration.
"""
import argparse,json,os,pathlib,tempfile,time
import numpy as np
from scipy import signal
from scanner import App,ROOT
from decoder_paths import decoder_bin
from multichannel import Job,Wideband,BLOCK,INPUT_RATE

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--groups',type=int,choices=(1,2,3,4),default=1)
    p.add_argument('--seconds',type=int,default=15,choices=range(10,61),metavar='10..60')
    p.add_argument('--base',type=pathlib.Path,default=pathlib.Path('/opt/sdr-smartscanner'))
    p.add_argument('--decoder-prefix',type=pathlib.Path)
    a=p.parse_args();base=a.base.resolve()
    prefix=a.decoder_prefix.resolve() if a.decoder_prefix else decoder_bin(base).parent
    fixture=base/'decoder-src/dsd-neo/tests/fixtures/iq/dmr_voice_synth.iq.json'
    if not fixture.is_file():raise SystemExit(f'Fixture inexistente: {fixture}')
    meta=json.loads(fixture.read_text())
    if meta['sample_format']!='cu8' or meta['sample_rate_hz']!=48000:raise SystemExit('Fixture incompatível')
    x=np.fromfile(fixture.parent/meta['data_file'],np.uint8).astype(np.float32)
    z=(x[::2]-127.5+1j*(x[1::2]-127.5))/127.5
    # Repeat the real synthetic DMR waveform in four independently shifted RF carriers.
    # One waveform is shared for memory efficiency; center frequencies stay inside an offline test.
    wide=signal.resample_poly(z,50,1).astype(np.complex64)
    offsets=(-850000,-300000,300000,850000)
    osc=[np.exp(2j*np.pi*f*np.arange(BLOCK)/INPUT_RATE).astype(np.complex64) for f in offsets]
    cfg=json.loads((ROOT/'config.json').read_text())
    cfg.update(digital_enabled=True,digital_authorized=[],hold_seconds=5,continuous_limit_seconds=0)
    receivers=[]
    for i in range(a.groups):
        center=150000000+i*3000000
        r=dict(id=i+1,start_hz=center-1000000,stop_hz=center+1000000,protocols=['dmr'],serial='offline',gain_db=28,ppm=0)
        receivers.append((r,center))
        for f in offsets:cfg['digital_authorized'].append(dict(hz=center+f,mode='dmr'))
    cfg['receivers']=[r for r,_ in receivers]
    if not (prefix/'bin/dsd-neo-smartscanner-meta').is_file():raise SystemExit('Ponte DSD-neo ausente')
    with tempfile.TemporaryDirectory(prefix='smartscanner-iq-check-') as tmp:
        t=pathlib.Path(tmp);(t/'decoder').symlink_to(prefix,target_is_directory=True)
        app=App(cfg,t/'data',True);jobs=[]
        try:
            for r,center in receivers:
                for f in offsets:
                    jobs.append(Job(app,r,center,dict(hz=center+f,mode='dmr')))
            banks=[Wideband() for _ in receivers]
            started=time.monotonic();nblocks=int(a.seconds*INPUT_RATE/BLOCK);late=0;worst=0
            print(f'Teste offline: {len(jobs)} canais reais DSD-neo; {a.groups} janela(s) virtual(is), {a.seconds}s.',flush=True)
            for k in range(nblocks):
                target=started+k*BLOCK/INPUT_RATE
                lag=time.monotonic()-target
                if lag>0.15:late+=1;worst=max(worst,lag)
                if lag>1:raise RuntimeError('Canalização não acompanha tempo real (>1s de atraso)')
                if lag<0:time.sleep(-lag)
                pos=(k*BLOCK)%len(wide)
                x=wide[pos:pos+BLOCK]
                if len(x)<BLOCK:x=np.concatenate((x,wide[:BLOCK-len(x)]))
                # Pad scaling avoids composite clipping; all carriers active together.
                composite=sum(x*o for o in osc)*.20
                if len(composite)!=BLOCK:raise RuntimeError('Bloco sintético incompleto')
                for g,bank in enumerate(banks):
                    frame=bank.process(composite)
                    for j in jobs[g*4:g*4+4]:j.feed(frame)
                if k and k%100==0:print(f'{k*BLOCK/INPUT_RATE:.0f}s: {sum(j.thread.is_alive() for j in jobs)}/{len(jobs)} decodificadores vivos',flush=True)
            time.sleep(.5)
            if not all(not j.event.is_set() for j in jobs):
                print('Aviso: pelo menos um processo encerrou antes do final.',flush=True)
            elapsed=time.monotonic()-started
        finally:
            for j in jobs:j.close()
            for j in jobs:j.thread.join()
        with app.connect() as db:
            rows=db.execute('SELECT receiver,hz,COUNT(*) n,SUM(duration) seconds FROM recordings GROUP BY receiver,hz ORDER BY receiver,hz').fetchall()
        results={(r['receiver'],r['hz']):r for r in rows}
        for r,center in receivers:
            for f in offsets:
                row=results.get((r['id'],center+f))
                print(f'RTL virtual {r["id"]} {(center+f)/1e6:.6f} MHz: {row["n"] if row else 0} WAV, {row["seconds"] if row else 0:.2f}s de áudio')
        ok=sum(bool(row['seconds']>=.5) for row in rows)
        print(f'Resultado: {ok}/{len(jobs)} canais com áudio válido; atraso >150 ms: {late} blocos; maior atraso: {worst:.3f}s; duração: {elapsed:.2f}s.')
        print('Arquivos temporários descartados. Não testa USB real, outros protocolos ou dois slots ativos.')
        return 0 if ok==len(jobs) and worst<=.5 else 1
if __name__=='__main__':raise SystemExit(main())
