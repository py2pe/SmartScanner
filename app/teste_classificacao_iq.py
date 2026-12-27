#!/usr/bin/env python3
"""Regression check with DSD-neo's own IQ fixtures, no radio or production DB."""
import argparse,json
from pathlib import Path
import numpy as np
from fm_discovery import evidence

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fixtures',type=Path,default=Path('/opt/sdr-smartscanner/decoder-src/dsd-neo/tests/fixtures/iq'))
    a=p.parse_args()
    # Synthetic protocol fixtures plus public upstream regression inputs.
    cases={'dmr_voice_synth':False,'dmr_voice':False,'p25p1_c4fm_cc':False,
           'nxdn48_synth':False,'nxdn96_synth':False,'nfm_notone_synth':True,
           'speech_nfm_synth':True,'nfm_squelch_real_a':True,'nfm_squelch_real_b':True}
    failed=0
    for name,is_fm in cases.items():
        m=json.loads((a.fixtures/(name+'.iq.json')).read_text())
        if m['sample_rate_hz']!=48000 or m['sample_format']!='cu8':raise ValueError(name)
        x=np.fromfile(a.fixtures/m['data_file'],np.uint8,count=48000*2*2).astype(np.float32)
        y=(x[::2]-127.5+1j*(x[1::2]-127.5))/128
        for offset in (-1000,0,1000):
            z=y*np.exp(2j*np.pi*offset*np.arange(len(y))/48000)
            results=[evidence(z[i:i+10500],48000,0,0,12000)[0] for i in range(0,len(z)-10500,10500)]
            ok=bool(results) and (any(results) if is_fm else not any(results))
            failed+=not ok
            print(f'{name:25s} {offset:+5d} Hz | {sum(results)}/{len(results)} classificados FM | {"OK" if ok else "FALHA"}')
    print(f'{len(cases)*3-failed}/{len(cases)*3} cenários aprovados. Não testa recepção real.')
    return int(bool(failed))
if __name__=='__main__':raise SystemExit(main())
