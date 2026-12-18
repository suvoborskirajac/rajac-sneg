#!/usr/bin/env python3
"""FSC research cards and incremental export, from checked numeric CLMS rasters only.
Run within existing pipeline after raw archive is verified. No network access or second downloader.
"""
import argparse, datetime as dt, gzip, hashlib, io, json, os, re, tempfile, zipfile, fcntl, sqlite3
from pathlib import Path
import numpy as np
from rasterio.io import MemoryFile
import rasterio
from rasterio.warp import reproject,Resampling
from otvoreni_prostor_v263 import grid
from izvoz_arhive import HASH,BOUNDS,sha
from shapely.geometry import shape
from shapely.ops import unary_union
from putevi_v248 import roads_geo, lines, split_edge

ID=re.compile(r'CLMS_WSI_FSC_020m_T34TDP_(\d{8}T\d{6})_S2[A-D]_V200\Z')
HEX=re.compile(r'[0-9a-f]{64}\Z')
ZONES=('all','grass','forest','other')

def encode(d):return json.dumps(d,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def atomic(p,b):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent,prefix='.'+p.name,delete=False) as f:
        f.write(b);f.flush();os.fsync(f.fileno());name=f.name
    os.chmod(name,0o644);os.replace(name,p)
def immutable(p,b):
    if p.exists():
        if p.read_bytes()!=b:raise ValueError('Immutable output differs: '+p.name)
    else:atomic(p,b)
def binding(name,b):return {'file':name,'bytes':len(b),'sha256':sha(b)}
def rd(b,sh,t,crs):
    with MemoryFile(b) as m,m.open() as d:
        if (d.shape,d.transform,d.crs)!=(sh,t,crs):raise ValueError('Raster grid mismatch')
        return d.read(1),d.read_masks(1)>0

def stats(x,w):
    total=float(w.sum()); valid=(x<=100)&(w>0); obs=float(w[valid].sum()); snow=float(np.dot(w[valid],x[valid].astype(float)/100))
    if total<=0:return None
    return {'area_ha':total/1e4,'observed_pct':100*obs/total,'snow_pct':100*snow/obs if obs else None,'snow_ha':snow/1e4 if obs else None,'lower_pct':100*snow/total,'upper_pct':min(100,100*(snow+total-obs)/total),'bins_pct':[100*float(w[m].sum())/total for m in (valid&(x==0),valid&(x>0)&(x<=25),valid&(x>25)&(x<=50),valid&(x>50),~valid)]}

class Context:
    def __init__(self,geo,root):
        self.root=Path(root); self.geo=Path(geo); self.cat=json.loads((self.root/'katalog.json').read_bytes());g=self.cat['grid']
        if sha((geo/'granica-radna.geojson').read_bytes())!=HASH or self.cat['boundary_sha256']!=HASH:raise ValueError('Boundary mismatch')
        self.sh,self.t,self.crs,w,m=grid(geo);self.inside=w>0; self.w=w[self.inside]; self.m={k:v[self.inside] for k,v in m.items()};n=len(self.w)
        b=(self.root/g['data']['file']).read_bytes(); assert sha(b)==g['data']['sha256']; data=gzip.decompress(b)
        if n!=g['cells'] or not np.array_equal(self.w,np.frombuffer(data,'<f8',count=n)):raise ValueError('Weight grid mismatch')
        self.strata={}
        def values(name):
            with rasterio.open(geo/name) as d:
                src=d.read(1).astype('float32');src[d.read_masks(1)==0]=np.nan;out=np.full(self.sh,np.nan,'float32');reproject(src,out,src_transform=d.transform,src_crs=d.crs,src_nodata=np.nan,dst_transform=self.t,dst_crs=self.crs,dst_nodata=np.nan,resampling=Resampling.nearest);return out[self.inside]
        elev=values('elevation.tif');slope=values('slope.tif');aspect=values('aspect_derived.tif');sun=values('winter_energy.tif')
        def groups(v,bins,labels):return [(label,np.isfinite(v)&(v>=lo)&(v<hi)) for label,lo,hi in zip(labels,bins,bins[1:])]+[('Нема податка',~np.isfinite(v))]
        self.strata['elevation']=groups(elev,list(range(300,901,50)),[f'{i}–{i+50} m' for i in range(300,900,50)])
        self.strata['slope']=groups(slope,[0,5,15,30,91],['0–5°','5–15°','15–30°','≥30°'])
        self.strata['aspect']=[('Равно (<5°)',np.isfinite(slope)&(slope<5)),('Север',(slope>=5)&((aspect>=315)|(aspect<45))),('Исток',(slope>=5)&(aspect>=45)&(aspect<135)),('Југ',(slope>=5)&(aspect>=135)&(aspect<225)),('Запад',(slope>=5)&(aspect>=225)&(aspect<315))]
        cuts=np.quantile(sun[np.isfinite(sun)],[1/3,2/3]);self.strata['sun']=groups(sun,[-np.inf,*cuts,np.inf],['Мања','Средња','Већа']);self.sun_cuts=cuts.tolist()
        geo_doc=json.loads((geo/'granica-radna.geojson').read_text());poly=unary_union([shape(f['geometry']) for f in geo_doc['features']]); net,_,_=roads_geo(json.loads((geo/'putevi-arhivski-20261109.geojson').read_text()),poly)
        rw=np.zeros(self.sh,float)
        for line in lines(net):
            coords=list(line.coords)
            for a,b in zip(coords,coords[1:]):
                for r,c,m,_ in split_edge(a,b,self.t,self.sh[1],self.sh[0]):rw[r,c]+=m
        self.road=rw[self.inside]
        if abs(self.road.sum()-net.length)>.01:raise ValueError('Road length not conserved')
    def analyze(self,pid,snow_b,qa_b,source):
        match=ID.fullmatch(pid)
        if not match:raise ValueError('Unsupported FSC identity/version')
        x,m=rd(snow_b,self.sh,self.t,self.crs);q,mq=rd(qa_b,self.sh,self.t,self.crs);x=x[self.inside];m=m[self.inside];q=q[self.inside];mq=mq[self.inside]
        valid=m&(x>=0)&(x<=100);good=valid&mq&(q>=0)&(q<=1)
        raw=np.where(valid,x,255).astype('u1');qa=np.where(good,x,255).astype('u1');snowsha,qsha=sha(snow_b),sha(qa_b);rev=sha((snowsha+qsha+self.cat['grid']['data']['sha256']).encode());date=dt.datetime.strptime(match[1],'%Y%m%dT%H%M%S').replace(tzinfo=dt.timezone.utc)
        payload=gzip.compress(raw.tobytes()+qa.tobytes(),compresslevel=6,mtime=0);name='proizvodi/'+rev+'.bin';immutable(self.root/name,payload)
        row=dict(id=pid,date=date.date().isoformat(),time=date.isoformat(),revision_sha256=rev,source_snow_sha256=snowsha,source_qa_sha256=qsha,raw_pct=round(stats(raw,self.w)['observed_pct'],5),grass_qa_pct=round(stats(qa,self.w*self.m['grass'])['observed_pct'],5),grass_qa_snow_pct=stats(qa,self.w*self.m['grass'])['snow_pct'],**binding(name,payload))
        report={'schema':1,'id':pid,'revision_sha256':rev,'boundary_sha256':HASH,'date':row['date'],'time':row['time'],'source':'verified_numeric_fsc','qa_class_pct':[100*float(self.w[valid&mq&(q==k)].sum())/self.w.sum() for k in range(4)],'sun_quantile_edges':self.sun_cuts,'rules':{}}
        for k,arr in [('raw',raw),('qa1',qa)]:
            out={'zones':{z:stats(arr,self.w*self.m[z]) for z in ZONES},'terrain':{},'roads':{}}
            # Prioritize stable open grass, keep whole-PIO separately.
            for zone in ('all','grass','forest','other'):
                out['terrain'][zone]={name:[dict(label=label,**s) for label,mask in vals if (s:=stats(arr,self.w*self.m[zone]*mask)) is not None] for name,vals in self.strata.items()}
            rv=(arr<=100)&(self.road>0);rlen=float(self.road[rv].sum());total=float(self.road.sum());out['roads']={'total_km':total/1000,'observed_pct':100*rlen/total,'snow_pct':float(np.dot(self.road[rv],arr[rv].astype(float))/rlen) if rlen else None,'classes_km':[float(self.road[mask].sum())/1000 for mask in (rv&(arr<=5),rv&(arr>5)&(arr<=50),rv&(arr>50),~rv)]}
            report['rules'][k]=out
        name='kartoni/'+sha((pid+'|'+rev).encode())+'.json';b=encode(report);immutable(self.root/name,b);row['card']=binding(name,b)
        return row

def historical(c,archive):
    records={r['id']:r for r in c.cat['products']}; done=0
    with zipfile.ZipFile(archive) as z:
        for n in sorted(z.namelist()):
            if not re.fullmatch(r'RAJAC-SNEG-20\d\d\.zip',n):continue
            with zipfile.ZipFile(io.BytesIO(z.read(n))) as a:
                for f in a.namelist():
                    if not f.startswith('FSC/') or not f.endswith('_FSCOG.tif'):continue
                    pid=f.split('/')[1];r=c.analyze(pid,a.read(f),a.read(f.removesuffix('FSCOG.tif')+'FSCOG-QA.tif'),'archive'); old=records[pid]
                    if r['revision_sha256']!=old['revision_sha256'] or r['sha256']!=old['sha256']:raise ValueError('Historical numeric revision mismatch')
                    old['card']=r['card'];done+=1
            print(n,done,flush=True)
    if done!=809:raise ValueError('Incomplete historical archive')
    atomic(c.root/'katalog.json',encode(c.cat));return done

def ingest(c,path):
    side=path.with_name(path.name+'.sha256'); checksum=side.read_text().split()[0].lower();b=path.read_bytes()
    if not HEX.fullmatch(checksum) or sha(b)!=checksum:raise ValueError('Unverified raw ZIP')
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        m=json.loads(z.read('manifest.json'))
        if m.get('proizvod')!='FSC':return None
        if m.get('granica_sha256')!=HASH:raise ValueError('Boundary not verified')
        pid=m['katalog']['Name'];
        if not ID.fullmatch(pid):raise ValueError('Unsupported FSC version')
        files={x['datoteka']:x['sha256_izlaza'] for x in m['slojevi']}
        def get(suffix):
            name=pid+'_'+suffix; info=z.getinfo(name)
            if info.file_size>30_000_000:raise ValueError('Oversized layer')
            bb=z.read(info)
            if sha(bb)!=files.get(name):raise ValueError('Layer checksum mismatch')
            return bb
        return c.analyze(pid,get('FSCOG.tif'),get('FSCOG-QA.tif'),'verified_received_fsc')

def update(c,raw_dir,ledger):
    # Read only the existing canonical ledger. Active, successfully archived FSC revisions only.
    with sqlite3.connect(ledger.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        active=db.execute("SELECT naziv,datum,sirovi_zip,sirovi_sha,kljuc FROM proizvodi WHERE aktivna=1 AND stanje='arhivirano' AND izvor='operativni' AND vrsta='FSC' ORDER BY datum,naziv").fetchall()
    if len({r['naziv'] for r in active})!=len(active):raise ValueError('Duplicate active ledger entries')
    rows={r['id']:r for r in c.cat['products']};failures=[];added=0;revised=0;unchanged=0
    for rec in active:
        try:
            filename=rec['sirovi_zip'];h=rec['sirovi_sha'];pid=rec['naziv']
            if not isinstance(filename,str) or not re.fullmatch(r'[A-Za-z0-9_.-]+\.zip',filename) or not HEX.fullmatch(h or '') or not ID.fullmatch(pid):raise ValueError('Invalid ledger binding')
            old=rows.get(pid);p=raw_dir/filename
            if old and old.get('ledger_raw_sha256')==h and old.get('ledger_key')==rec['kljuc']:
                # Public results were verified when created; make sure they still exist and match.
                if all((c.root/x['file']).is_file() and sha((c.root/x['file']).read_bytes())==x['sha256'] for x in (old,old['card'])):
                    unchanged+=1;continue
            if p.is_symlink() or not p.is_file() or sha(p.read_bytes())!=h:raise ValueError('Missing/invalid ledger raw ZIP')
            r=ingest(c,p)
            if not r or r['id']!=pid or r['date']!=rec['datum']:raise ValueError('Product/ledger mismatch')
            r['ledger_raw_sha256']=h;r['ledger_key']=rec['kljuc']
            if old and old['revision_sha256']!=r['revision_sha256']:revised+=1
            elif not old:added+=1
            else:unchanged+=1
            rows[pid]=r
        except Exception as e:failures.append({'id':rec['naziv'],'error':str(e)})
    # Retain immutable past assets. Atomic index publication only after output files exist.
    c.cat['products']=sorted(rows.values(),key=lambda r:(r['date'],r['id']))
    if active:
        newest=next((r for r in reversed(c.cat['products']) if r.get('ledger_raw_sha256')),None)
        if newest:
            prev=[r for r in c.cat['products'] if 0<(dt.date.fromisoformat(newest['date'])-dt.date.fromisoformat(r['date'])).days<=14]
            if prev:
                def qa(r):return np.frombuffer(gzip.decompress((c.root/r['file']).read_bytes()),'u1')[len(c.w):]
                y=qa(newest);grass=c.m['grass'];den=c.w[grass].sum()
                # Prefer a quality-qualified previous pair, otherwise show limited coverage explicitly.
                qualified=[r for r in prev if 100*c.w[grass&(qa(r)<=100)&(y<=100)].sum()/den>=80]
                c.cat['default_pair']=[(qualified or prev)[-1]['id'],newest['id']]
    c.cat['source']='Нумеричка архива и проверени примљени FSC производи; није потврда свежег циклуса'
    atomic(c.root/'katalog.json',encode(c.cat));return {'added':added,'revised':revised,'unchanged':unchanged,'failed':failures,'total':len(rows)}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--geo',type=Path,required=True);p.add_argument('--out',type=Path,required=True);g=p.add_mutually_exclusive_group(required=True);g.add_argument('--archive',type=Path);g.add_argument('--raw-dir',type=Path);p.add_argument('--ledger',type=Path);a=p.parse_args()
    if a.raw_dir and not a.ledger:p.error('--raw-dir requires --ledger')
    if a.raw_dir and (a.out.resolve()==a.raw_dir.resolve() or a.out.resolve() in a.raw_dir.resolve().parents or a.raw_dir.resolve() in a.out.resolve().parents):p.error('Separate source/output directories required')
    # Explicit output target and serialization. Raw input files are never changed.
    with (a.out/'.kartoni.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);c=Context(a.geo,a.out)
        if a.archive:print('Historical cards:',historical(c,a.archive))
        else:
            report=update(c,a.raw_dir,a.ledger);print(json.dumps(report,ensure_ascii=False,indent=2));raise SystemExit(2 if report['failed'] else 0)
