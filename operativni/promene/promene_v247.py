#!/usr/bin/env python3
"""FSC changes on native 20 m grid, with explicit verified product bindings.
Private export only. No network or modification of the input catalog.
"""
import argparse, base64, datetime as dt, fcntl, hashlib, io, json, math, os, re, tempfile
from pathlib import Path
import numpy as np
import rasterio as rio
from rasterio.features import geometry_mask
from rasterio.warp import reproject, Resampling
from rasterio.transform import from_bounds
from shapely.geometry import shape, mapping
from shapely.ops import transform, unary_union
import shapely
from pyproj import Transformer
from PIL import Image
UTC=dt.timezone.utc
HASH='fcbde440b4750dc7bf77897bc911bed0611d34939910e8f3a76e957b39645a00'
BOUNDS=[20.152466,44.118551,20.304077,44.167564]
RULES=('raw','qa1')
NAMES=['Повећање снежне фракције','Смањење снежне фракције','Унутар прага промене','Без снега оба пута','Нема упоредивих осматрања']
COLORS=['3573b9','d7772c','ebf0f6','669871','8e9398']
HEX=re.compile('[0-9a-f]{64}\\Z'); ID=re.compile('[A-Za-z0-9_.-]{1,200}\\Z')
def require(x,msg):
    if not x:raise ValueError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def now():return dt.datetime.now(UTC)
def time(s):
    require(isinstance(s,str),'missing time');d=dt.datetime.fromisoformat(s.replace('Z','+00:00'));require(d.tzinfo is not None,'time without zone');return d.astimezone(UTC)
def day(s):return dt.date.fromisoformat(s)
def interval(x):
    a,b=time(x['start_utc']),time(x['end_utc']);require(a<=b,'invalid observation interval');return a,b
def verified(p,limit=25_000_000):
    require(p.is_file() and p.stat().st_size<=limit,'missing or too large '+p.name);b=p.read_bytes(); h=p.with_name(p.name+'.sha256').read_text().split()[0];require(HEX.fullmatch(h) and sha(b)==h,'invalid SHA '+p.name);return b
def atomic(p,b):
    p.parent.mkdir(parents=True,exist_ok=True);fd,t=tempfile.mkstemp(dir=p.parent,prefix='.tmp-');
    try:
        with os.fdopen(fd,'wb') as f:f.write(b);f.flush();os.fsync(f.fileno())
        os.chmod(t,0o600);os.replace(t,p)
    finally:
        if os.path.exists(t):os.unlink(t)
def encode(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def save_verified(p,x):
    b=encode(x);atomic(p,b);atomic(p.with_name(p.name+'.sha256'),(sha(b)+'\n').encode())
def boundary(p):
    b=p.read_bytes();require(sha(b)==HASH,'boundary hash mismatch');d=json.loads(b);g=unary_union([shape(f['geometry']) for f in d['features']]);require(g.is_valid and not g.is_empty,'invalid geometry');return g

def grid(ds):
    t=ds.transform;require(ds.crs and ds.crs.to_epsg()==32634 and ds.count==1 and abs(t.a-20)<1e-6 and abs(t.e+20)<1e-6 and abs(t.b)<1e-9 and abs(t.d)<1e-9,'expected native UTM 34N, 20 m, north up');require(0<ds.width*ds.height<=4_000_000,'raster too large');return (ds.width,ds.height,t,ds.crs)
def read_layer(root,s):
    rel=Path(s['path']);require(not rel.is_absolute() and '..' not in rel.parts,'unsafe raster path');p=(root/rel).resolve();require(root.resolve() in p.parents and p.is_file() and p.stat().st_size<=40_000_000,'raster missing or unsafe');b=p.read_bytes();require(HEX.fullmatch(s['sha256']) and sha(b)==s['sha256'],'raster hash mismatch');
    with rio.MemoryFile(b) as mem, mem.open() as ds:
        g=grid(ds);a=ds.read(1,masked=True).astype(np.float64).filled(np.nan)
    valid=np.isfinite(a)&(a>=0)&(a<=100)
    require(not np.any(np.isfinite(a)&~valid&~np.isin(a,[205,255])),'unexpected FSC numerical code (expected 0–100, masked, 205 or 255)')
    a[~valid]=np.nan;return a,g

def area_weights(geo,g):
    w,h,t,crs=g;project=Transformer.from_crs(4326,crs,always_xy=True).transform;geom=transform(project,geo);require(geom.is_valid,'invalid projected boundary');
    from shapely.geometry import box
    require(box(*rio.transform.array_bounds(h,w,t)).covers(geom),'raster does not cover full PIO boundary')
    hit=~geometry_mask([mapping(geom)],(h,w),t,all_touched=True);rr,cc=np.nonzero(hit)
    x=t.c+cc*20;y=t.f-rr*20;cells=shapely.box(x,y-20,x+20,y)
    shapely.prepare(geom);full=shapely.covers(geom,cells);areas=np.full(len(cells),400.0);areas[~full]=shapely.area(shapely.intersection(cells[~full],geom));weights=np.zeros((h,w),dtype=float);weights[rr,cc]=areas
    require(abs(weights.sum()-geom.area)<max(1,geom.area*1e-7),'boundary area not conserved');return weights

def stats(a,b,w,threshold):
    inside=w>0;common=inside&np.isfinite(a)&np.isfinite(b);d=np.zeros(a.shape);d[common]=b[common]-a[common];classes=np.zeros(a.shape,dtype=np.uint8);classes[inside]=5;classes[common]=3;classes[common&(d>=threshold)]=1;classes[common&(d<=-threshold)]=2;classes[common&(a==0)&(b==0)]=4
    total=float(w.sum());cw=float(w[common].sum()); c=[]
    for i,n in enumerate(NAMES,1):
        m=float(w[classes==i].sum());c.append({'name':n,'ha':m/10000,'pct':100*m/total})
    change=float((w[common]*d[common]).sum()/100);return classes,{'area_ha':total/10000,'common_pct':100*cw/total,'common_ha':cw/10000,'delta_ha':change/10000 if cw else None,'delta_pp_common':100*change/cw if cw else None,'before_snow_ha_common':float((w[common]*a[common]).sum()/1e6) if cw else None,'after_snow_ha_common':float((w[common]*b[common]).sum()/1e6) if cw else None,'classes':c}
def render(classes,g):
    w,h,t,crs=g;dst=np.zeros((400,900),dtype=np.uint8);reproject(classes,dst,src_transform=t,src_crs=crs,dst_transform=from_bounds(*BOUNDS,900,400),dst_crs='EPSG:4326',src_nodata=0,dst_nodata=0,resampling=Resampling.nearest);palette=np.array([[0,0,0,0]]+[list(bytes.fromhex(c))+[255] for c in COLORS],dtype=np.uint8);out=io.BytesIO();Image.fromarray(palette[dst],'RGBA').save(out,format='PNG',optimize=True);return 'data:image/png;base64,'+base64.b64encode(out.getvalue()).decode()

def validate_catalog(cat):
    require(cat['schema']==1 and cat['boundary_sha256']==HASH,'catalog schema/boundary');time(cat['published_utc']);by={}
    for e in cat['entries']:
        require(ID.fullmatch(e['id']) and e['id'] not in by and HEX.fullmatch(e['revision_sha256']) and e['boundary_sha256']==HASH and {'FSC':20,'GFSC':60}.get(e['type'])==e['resolution'],'catalog record invalid');day(e['date']);by[e['id']]=e
    return by

def produce(cat,manifest,root,geo,threshold=5,max_days=14,min_common=80,clock=None,max_age=18):
    clock=clock or now();require(0<threshold<=100 and 1<=max_days<=60 and 0<min_common<=100 and 0<max_age<=72,'invalid settings');by=validate_catalog(cat)
    require(manifest['schema']==1 and manifest['boundary_sha256']==HASH,'manifest schema/boundary');success=time(manifest['last_success_utc']);require(0<=(clock-success).total_seconds()/3600<=max_age,'source cycle stale or future')
    bindings={}
    for e in manifest['products']:
        k=e['id'];require(k not in bindings and k in by and e['revision_sha256']==by[k]['revision_sha256'] and by[k]['type']=='FSC','invalid active revision binding');bindings[k]=e
    # Select newest active FSC by product date, then actual observation end, not by GFSC publication.
    def obs(e,q):return e.get('observations',{}).get(q)
    fsc=[e for e in by.values() if e['type']=='FSC']
    fsc.sort(key=lambda e:(e['date'],interval(obs(e,'raw'))[1] if obs(e,'raw') else dt.datetime.min.replace(tzinfo=UTC),e['id']),reverse=True)
    info={'schema':1,'version':'24.7','checked_utc':clock.isoformat(),'source_success_utc':success.isoformat(),'catalog_sha256':sha(encode(cat)),'status':'no_fsc','pair':None,'threshold_pp':threshold,'max_gap_days':max_days,'min_common_pct':min_common,'max_cycle_age_hours':max_age,'boundary_sha256':HASH}
    if not fsc:return info
    b=fsc[0];info['latest_fsc_id']=b['id'];info['latest_fsc_revision']=b['revision_sha256']
    if not obs(b,'raw'):info['status']='latest_unobserved';return info
    if b['id'] not in bindings:info['status']='missing_latest_raster';return info
    endb=interval(obs(b,'raw'))[1];startb=interval(obs(b,'raw'))[0];require(endb<=clock,'future observation')
    info['latest_observation_utc']=endb.isoformat()
    a=None
    for e in fsc[1:]:
        gap=(day(b['date'])-day(e['date'])).days
        if gap>max_days:break
        if gap>0 and obs(e,'raw') and interval(obs(e,'raw'))[1]<startb:a=e;break
    if not a:info['status']='no_recent_pair';return info
    if a['id'] not in bindings:info['status']='missing_previous_raster';return info
    # Require the actual acquisition gap as well as product dates.
    if (startb-interval(obs(a,'raw'))[1]).total_seconds()>max_days*86400:info['status']='no_recent_pair';return info
    pair={'schema':1,'type':'FSC','resolution':20,'boundary_sha256':HASH,'bounds':BOUNDS,'threshold_pp':threshold,'layers':{}}
    for k,e in [('before',a),('after',b)]:pair[k]={x:e[x] for x in ('id','date','revision_sha256')}
    arrays={};native=None
    for q in RULES:
        av,ag=read_layer(root,bindings[a['id']]['layers'][q]);bv,bg=read_layer(root,bindings[b['id']]['layers'][q]);require(ag==bg and (native is None or native==ag),'native grid mismatch; do not resample for analysis');native=ag;arrays[q]=(av,bv)
    for raw,qa in zip(arrays['raw'],arrays['qa1']):
        keep=np.isfinite(qa);require(np.all(np.isfinite(raw[keep])) and np.allclose(raw[keep],qa[keep],rtol=0,atol=.001),'QA1 is not a subset of RAW')
    w=area_weights(geo,native)
    for q,(av,bv) in arrays.items():
        oa,ob=obs(a,q),obs(b,q)
        for arr,o,e in [(av,oa,a),(bv,ob,b)]:
            if np.any(np.isfinite(arr)&(w>0)):
                require(o is not None,'valid pixels without observation time');x,y=interval(o);r,s=interval(obs(e,'raw'));require(r<=x<=y<=s,'QA observation inconsistent with RAW')
        if oa and ob:require(interval(oa)[1]<interval(ob)[0],'overlapping observation intervals')
        cl,st=stats(av,bv,w,threshold);pair['layers'][q]={'png':render(cl,native),'stats':st,'observations':[oa,ob]}
    pair['id']=sha(encode({'algorithm':'24.7.0','before':pair['before'],'after':pair['after'],'boundary':HASH,'threshold':threshold,'raster_sha256':[[bindings[e['id']]['layers'][q]['sha256'] for q in RULES] for e in (a,b)]}))
    info['pair']=pair;info['status']='qualified' if pair['layers']['qa1']['stats']['common_pct']>=min_common else 'limited_coverage';return info

def run(catalog,manifest,root,boundary_file,out,**kw):
    # Caller must choose a private directory separate from input roots.
    out=out.resolve();root=root.resolve();require('public_html' not in out.parts and 'www' not in out.parts and out!=root and root not in out.parents and out not in root.parents,'output must be a separate private directory');
    for p in (catalog,manifest,boundary_file):require(out not in p.resolve().parents,'output overlaps input')
    out.mkdir(parents=True,exist_ok=True,mode=0o700);p=out/'promene-v247.json'
    with (out/'cycle.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        previous=None
        try:
            old=json.loads(verified(p));previous=old.get('pair') or old.get('previous_pair')
        except (OSError,ValueError,KeyError,IndexError):pass
        try:
            cat=json.loads(verified(catalog));m=json.loads(verified(manifest));result=produce(cat,m,root,boundary(boundary_file),**kw)
            if result['pair']:
                pair=result['pair'];hp=out/'istorija'/(pair['id']+'.json')
                if hp.exists():require(json.loads(verified(hp))==pair,'pair ID conflict')
                else:save_verified(hp,pair)
            else:result['previous_pair']=previous
            save_verified(p,result);return result
        except Exception as e:
            save_verified(p,{'schema':1,'version':'24.7','status':'error','boundary_sha256':HASH,'checked_utc':now().isoformat(),'pair':None,'previous_pair':previous});raise

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('catalog','manifest','rasters','boundary','out'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--threshold',type=float,default=5);p.add_argument('--max-days',type=int,default=14);p.add_argument('--min-common',type=float,default=80);p.add_argument('--max-age',type=float,default=18);a=p.parse_args();r=run(a.catalog,a.manifest,a.rasters,a.boundary,a.out,threshold=a.threshold,max_days=a.max_days,min_common=a.min_common,max_age=a.max_age);print(json.dumps({k:v for k,v in r.items() if k not in ('pair','previous_pair')},ensure_ascii=False))
if __name__=='__main__':main()
