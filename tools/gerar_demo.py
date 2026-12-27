"""Demonstração documental da interface com API simulada; não acessa rádio ou servidor real."""
import json, math, random
from pathlib import Path


root=Path(__file__).resolve().parents[1]
cfg=json.loads((root/'app/config.json').read_text())
cfg.update(multichannel_enabled=True,max_channels_per_rtl=4,automatic_digital_enabled=True,automatic_fm_enabled=True)
rng=random.Random(92)
for r,mode in zip(cfg['receivers'],('smart','manual','native','smart')):r['gain_mode']=mode
receivers=[]
for r in cfg['receivers']:
    i=r['id']; center=r['start_hz']+990000
    freqs=[center-600000,center-200000,center+260000,center+650000]
    vals=[round(-81+rng.uniform(-1.7,1.7)+sum(37*math.exp(-((j-k)/2.0)**2) for k in (70,130,196)),1) for j in range(256)]
    ps=[r['protocols'][0],r['protocols'][1],r['protocols'][-1]]
    channels=[dict(position=j+1,frequency=freqs[j],protocol=ps[j],status='gravando' if j!=1 else 'hold',afc_hz=200 if ps[j]!='tetra' else 0,afc_status='corrigindo' if ps[j]!='tetra' else 'nativo DSD-neo',hold_remaining=9.2 if j==1 else 15,recordings_live=[dict(slot=1 if ps[j]=='dmr' else None,seconds=round(4.3+j*3.2,1),speaking=j!=1)]+([dict(slot=2,seconds=6.1,speaking=True)] if ps[j]=='dmr' and j!=1 else [])) for j in range(3 if i==1 else 2)]
    receivers.append(dict(id=i,gain_mode=r['gain_mode'],gain_current_db=None if r['gain_mode']=='native' else 28 if r['gain_mode']=='manual' else 33.8,gain_next_db=36.4 if r['gain_mode']=='smart' else None,status='multicanal ativo',center=center,tuning_center=center,floor=-79.4,clip=0,spectrum=vals,window=1,window_count=(r['stop_hz']-r['start_hz'])//2000000,sweep_seconds=7.2+i,channels=channels,hits=[dict(hz=f,width=10000,snr=29.2-j*2) for j,f in enumerate(freqs[:2])]))
status=dict(simulation=True,receivers=receivers,config=cfg,paused=[],decoder=dict(available=True,integrated=True,metadata=True),disk_free_bytes=26*1073741824,frequency_names={},cpu_load=43.2)
records=[]
for j,(freq,protocol,name,metadata) in enumerate([
    (149150000,'fm','Laboratório · VHF',{'observed_tones':['CTCSS 88.5 Hz'],'fm_backend':'dsd-neo'}),
    (371250000,'dmr','Canal de teste A',{'talkgroups':[101],'color_codes':[1],'source_ids':['11'],'slots':[1]}),
    (391350000,'tetra','Rede demonstrativa',{'talkgroups':[202],'color_codes':[2],'source_ids':['22']}),
    (150300000,'p25','Canal de teste B',{'talkgroups':[303],'nacs':[0x123],'source_ids':['33']}),
    (151250000,'nxdn','Laboratório · Digital',{'talkgroups':[404],'rans':[4],'source_ids':['44']}),
    (441250000,'dmr','Canal de teste C',{'talkgroups':[505],'color_codes':[5],'source_ids':['55'],'slots':[2]})]):
    records.append(dict(id=j+1,hz=freq,channel_hz=freq,frequency_name=name,time=f'2026-01-01T12:00:{54-j*7:02d}-03:00',protocol=protocol,duration=round(4.5+j*1.7,1),metadata=json.dumps(metadata),tg_names={str(t):'Grupo de teste' for t in metadata.get('talkgroups',[])}))

# A mesma interface, sem alterações nos componentes visuais, com API local simulada.
html=(root/'app/web/index.html').read_text()
api={"/api/me":{"role":"admin"},"/api/status":status,"/api/recordings":{"rows":records,"page":1,"total":len(records),"page_size":50,"snapshot":6}}
script="<script>const demoAPI="+json.dumps(api,ensure_ascii=False)+"; window.fetch=async(input,opts={})=>{const path=String(input).split('?')[0];if(path==='/api/action')return new Response(JSON.stringify({error:'Demonstração somente leitura'}),{status:403});let data=structuredClone(demoAPI[path]||[]);if(path==='/api/recordings'){let q=new URLSearchParams(String(input).split('?')[1]);let f=q.get('frequency');if(f){let hz=Number(f.replace(',','.'))*1e6;data.rows=data.rows.filter(r=>Math.abs(r.hz-hz)<625);data.total=data.rows.length;}}return new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});};</script>"
html=html.replace('<script>',script+'<script>',1)
html=html.replace('</head>','<style>body::before{content:"DEMONSTRAÇÃO — DADOS FICTÍCIOS, SEM RF";display:block;text-align:center;background:#284454;color:#fff;padding:8px;font:bold 13px system-ui}</style></head>',1)
(root/'docs/telas/demo.html').write_text(html)
if __name__=='__main__':
    print('Demonstração HTML criada. Abra docs/telas/demo.html no navegador local.')
