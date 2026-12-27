"""Channel grouping, names, pagination and bounded WAV retention."""
import decimal, json, logging
LOG=logging.getLogger('scanner')
RETENTION_LIMIT=100
PAGE_SIZE=50
MIN_RECORDING_SECONDS=2
GRID=1250
def channel(hz):
    # 1.25 kHz grouping keeps common 6.25/12.5 kHz channel rasters distinct.
    return ((int(hz)+GRID//2)//GRID)*GRID
def parse_frequency(value):
    try:
        n=decimal.Decimal(value.strip().replace(',','.'))*1000000
        if not n.is_finite() or n!=n.to_integral_value() or not 24000000<=n<=1800000000:raise ValueError
        return channel(int(n))
    except (decimal.InvalidOperation,ValueError,AttributeError):raise ValueError('Informe frequência em MHz (ex.: 393.825000).')
def init(db):
    if 'channel_hz' not in {r[1] for r in db.execute('PRAGMA table_info(recordings)')}:
        db.execute('ALTER TABLE recordings ADD COLUMN channel_hz INTEGER')
    db.execute('UPDATE recordings SET channel_hz=((hz+625)/1250)*1250 WHERE channel_hz IS NULL')
    db.execute('CREATE INDEX IF NOT EXISTS rec_channel_id ON recordings(channel_hz,id DESC)')
    db.execute('CREATE INDEX IF NOT EXISTS rec_path ON recordings(path)')
    db.execute('CREATE TABLE IF NOT EXISTS frequency_names(channel_hz INTEGER PRIMARY KEY,name TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS tg_names(channel_hz INTEGER,protocol TEXT,tg INTEGER,name TEXT NOT NULL,PRIMARY KEY(channel_hz,protocol,tg))')
def prune(db,base,recorddir,hz=None):
    """Only published indexed WAV files. Unlink before deleting row; failed files stay for retry."""
    if hz is None:
        rows=db.execute('SELECT id,path FROM (SELECT id,path,ROW_NUMBER() OVER (PARTITION BY channel_hz ORDER BY id DESC) AS n FROM recordings) WHERE n>?',(RETENTION_LIMIT,)).fetchall()
    else:
        rows=db.execute('SELECT id,path FROM recordings WHERE channel_hz=? ORDER BY id DESC LIMIT -1 OFFSET ?',(hz,RETENTION_LIMIT)).fetchall()
    for row in rows:
        try:
            p=(base/row['path']).resolve()
            if not p.is_relative_to(recorddir.resolve()) or p.suffix.lower()!='.wav':
                LOG.warning('Retenção: caminho inválido ignorado (ID %s)',row['id']);continue
            # No removal if a retained row references the same path.
            if not db.execute('SELECT 1 FROM recordings WHERE path=? AND id<>? LIMIT 1',(row['path'],row['id'])).fetchone():
                p.unlink(missing_ok=True)
            db.execute('DELETE FROM recordings WHERE id=?',(row['id'],))
        except OSError as e:LOG.warning('Retenção: falha ID %s: %s',row['id'],e)
def record_page(db,hz,page,snapshot=None):
    if snapshot is None:snapshot=db.execute('SELECT COALESCE(MAX(id),0) FROM recordings').fetchone()[0]
    where=' WHERE r.id<=?'+(' AND r.channel_hz=?' if hz is not None else '')
    args=(snapshot,hz) if hz is not None else (snapshot,)
    total=db.execute('SELECT COUNT(*) FROM recordings r'+where,args).fetchone()[0]
    page=min(page,max(1,(total+PAGE_SIZE-1)//PAGE_SIZE))
    rows=db.execute('SELECT r.*,(SELECT name FROM frequency_names f WHERE f.channel_hz=r.channel_hz) AS frequency_name FROM recordings r'+where+' ORDER BY r.id DESC LIMIT ? OFFSET ?',args+(PAGE_SIZE,(page-1)*PAGE_SIZE)).fetchall()
    result=[]
    for row in rows:
        r=dict(row);r['tg_names']={}
        try:groups=json.loads(r.get('metadata') or '{}').get('talkgroups',[])
        except (ValueError,AttributeError,TypeError):groups=[]
        if not isinstance(groups,list):groups=[]
        for tg in groups:
            if type(tg) is not int or not 0<tg<2**32:continue
            label=db.execute('SELECT name FROM tg_names WHERE channel_hz=? AND protocol=? AND tg=?',(r['channel_hz'],r['protocol'],tg)).fetchone()
            if label:r['tg_names'][str(tg)]=label[0]
        result.append(r)
    return {'rows':result,'page':page,'total':total,'page_size':PAGE_SIZE,'snapshot':snapshot}
def set_name(db,data):
    hz=channel(int(data['hz']))
    if not 24000000<=hz<=1800000000:raise ValueError('Frequência inválida.')
    name=data['name']
    if not isinstance(name,str) or len(name)>100:raise ValueError('Nome: até 100 caracteres.')
    name=name.strip()
    if data['action']=='frequency_name':
        if name:db.execute('INSERT INTO frequency_names VALUES(?,?) ON CONFLICT(channel_hz) DO UPDATE SET name=excluded.name',(hz,name))
        else:db.execute('DELETE FROM frequency_names WHERE channel_hz=?',(hz,))
    else:
        protocol=data['protocol'];tg=int(data['tg'])
        if protocol not in ('dmr','tetra','p25','p25p2','nxdn') or not 0<tg<2**32:raise ValueError('TG inválido.')
        if name:db.execute('INSERT INTO tg_names VALUES(?,?,?,?) ON CONFLICT(channel_hz,protocol,tg) DO UPDATE SET name=excluded.name',(hz,protocol,tg,name))
        else:db.execute('DELETE FROM tg_names WHERE channel_hz=? AND protocol=? AND tg=?',(hz,protocol,tg))
