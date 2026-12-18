#!/usr/bin/env python3
"""Publish compact numeric FSC archive, not image-derived values. No source writes."""
import argparse,datetime as dt,gzip,hashlib,io,json,re,zipfile
from pathlib import Path
import numpy as np
from rasterio.io import MemoryFile
from rasterio.warp import reproject,Resampling
from rasterio.transform import from_bounds
from otvoreni_prostor_v263 import grid
HASH='fcbde440b4750dc7bf77897bc911bed0611d34939910e8f3a76e957b39645a00'
BOUNDS=[20.152466,44.118551,20.304077,44.167564]
def sha(x):return hashlib.sha256(x).hexdigest()
def save(out,name,b):
    (out/name).write_bytes(b);return {'file':name,'sha256':sha(b),'bytes':len(b)}
def pack(out,name,b):return save(out,name,gzip.compress(b,compresslevel=6,mtime=0))
def main(archive,geo,out):
    if out.exists() and any(out.iterdir()):raise ValueError('Output must be empty')
    out.mkdir(parents=True,exist_ok=True);(out/'proizvodi').mkdir()
    assert sha((geo/'granica-radna.geojson').read_bytes())==HASH
    sh,t,crs,w,masks=grid(geo);inside=w>0;weights=w[inside].astype('<f8');zones=np.where(masks['grass'],1,np.where(masks['forest'],2,3))[inside].astype('u1');n=len(weights)
    mapping=np.zeros(sh,np.int32);mapping[inside]=np.arange(1,n+1,dtype=np.int32);dst=np.zeros((400,900),np.int32)
    reproject(mapping,dst,src_transform=t,src_crs=crs,dst_transform=from_bounds(*BOUNDS,900,400),dst_crs='EPSG:4326',src_nodata=0,dst_nodata=0,resampling=Resampling.nearest)
    shared=pack(out,'mreza.bin',weights.tobytes()+zones.tobytes()+dst.astype('<u4').tobytes())
    gh=shared['sha256'];rows=[];seen=set();grass=zones==1
    with zipfile.ZipFile(archive) as z:
        for name in sorted(z.namelist()):
            if not re.fullmatch(r'RAJAC-SNEG-20\d\d\.zip',name):continue
            with zipfile.ZipFile(io.BytesIO(z.read(name))) as a:
                for s in sorted(a.namelist()):
                    if not s.startswith('FSC/') or not s.endswith('_FSCOG.tif'):continue
                    pid=s.split('/')[1];match=re.fullmatch(r'CLMS_WSI_FSC_020m_T34TDP_(\d{8}T\d{6})_S2[A-D]_V200',pid)
                    if not match or pid in seen:raise ValueError('Unexpected product '+pid)
                    seen.add(pid);stamp=dt.datetime.strptime(match[1],'%Y%m%dT%H%M%S').replace(tzinfo=dt.timezone.utc);prefix=s.removesuffix('FSCOG.tif')
                    def rd(p):
                        b=a.read(p)
                        with MemoryFile(b) as mem,mem.open() as d:
                            if (d.shape,d.transform,d.crs)!=(sh,t,crs):raise ValueError('Grid mismatch '+pid)
                            return d.read(1)[inside],d.read_masks(1)[inside]>0,sha(b)
                    x,m,snowsha=rd(s);q,mq,qsha=rd(prefix+'FSCOG-QA.tif');valid=m&(x>=0)&(x<=100);good=valid&mq&(q>=0)&(q<=1)
                    raw=np.where(valid,x,255).astype('u1');qa=np.where(good,x,255).astype('u1');revision=sha((snowsha+qsha+gh).encode());f=pack(out,'proizvodi/'+revision+'.bin',raw.tobytes()+qa.tobytes());
                    gvalid=good&grass;gc=float(weights[gvalid].sum());rows.append(dict(id=pid,date=stamp.date().isoformat(),time=stamp.isoformat(),revision_sha256=revision,source_snow_sha256=snowsha,source_qa_sha256=qsha,raw_pct=round(100*weights[valid].sum()/weights.sum(),5),grass_qa_pct=round(100*gc/weights[grass].sum(),5),grass_qa_snow_pct=round(float((weights[gvalid]*x[gvalid]).sum()/gc),5) if gc else None,**f))
            print(name,len(rows),flush=True)
    rows.sort(key=lambda r:(r['date'],r['id']));assert len(rows)==809
    # Latest snowy winter pair satisfying single-observation QA thresholds; actual common coverage checked in UI.
    winter=[r for r in rows if r['date'][5:7] in ('11','12','01','02','03') and r['grass_qa_pct']>=80]
    defaults=None
    for b in reversed(winter):
        earlier=[a for a in winter if 0<(dt.date.fromisoformat(b['date'])-dt.date.fromisoformat(a['date'])).days<=14 and max(a['grass_qa_snow_pct'] or 0,b['grass_qa_snow_pct'] or 0)>=10]
        if earlier:defaults=[earlier[-1]['id'],b['id']];break
    manifest={'schema':1,'version':'26.1-archive','source':'Архивски FSC исечци 2016–2026; није оперативни каталог','archive_sha256':sha(archive.read_bytes()),'boundary_sha256':HASH,'bounds':BOUNDS,'grid':{'crs':'EPSG:32634','resolution':20,'width':sh[1],'height':sh[0],'transform':list(t)[:6],'cells':n,'map_width':900,'map_height':400,'data':shared,'area_ha':float(weights.sum()/1e4),'grass_ha':float(weights[grass].sum()/1e4)},'default_pair':defaults,'products':rows}
    (out/'katalog.json').write_text(json.dumps(manifest,ensure_ascii=False,separators=(',',':'),allow_nan=False),encoding='utf-8');print('DEFAULT',defaults,'products',len(rows),'cells',n,flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--archive',type=Path,required=True);p.add_argument('--geo',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args();main(a.archive,a.geo,a.out)
