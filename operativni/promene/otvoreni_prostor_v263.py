import argparse,csv,datetime as dt,hashlib,io,json,re,zipfile
from pathlib import Path
from collections import Counter
import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.warp import reproject,Resampling
from rasterio.features import rasterize
from shapely.geometry import shape
from shapely.ops import transform,unary_union
import shapely
from pyproj import Transformer

def grid(geo):
    g=transform(Transformer.from_crs(4326,32634,always_xy=True).transform,unary_union([shape(f['geometry']) for f in json.loads((geo/'granica-radna.geojson').read_bytes())['features']]))
    with rasterio.open(geo/'QA-FSC-UCESTALOST.tif') as d: sh,t,crs=d.shape,d.transform,d.crs
    if crs.to_epsg()!=32634 or (t.a,t.e,t.b,t.d)!=(20,-20,0,0):raise ValueError('Unexpected grid')
    rr,cc=np.indices(sh);x=t.c+cc*20;y=t.f-rr*20
    inside=rasterize([(g,1)],out_shape=sh,transform=t,all_touched=True).astype(bool)
    edge=rasterize([(g.boundary,1)],out_shape=sh,transform=t,all_touched=True).astype(bool)
    w=inside.astype(float)*400;w[edge]=shapely.area(shapely.intersection(shapely.box(x[edge],y[edge]-20,x[edge]+20,y[edge]),g))
    if abs(w.sum()-g.area)>.1:raise ValueError('Incomplete boundary')
    with rasterio.open(geo/'stabilna_vegetacija_10m.tif') as d:
        a=d.read(1)
        def proj(mask):
            dest=np.zeros(sh,dtype='float32');reproject(mask.astype('float32'),dest,src_transform=d.transform,src_crs=d.crs,dst_transform=t,dst_crs=crs,resampling=Resampling.average);return dest
        coverage=proj(a!=3);grass=proj(a==1);forest=proj(a==2)
    masks={'all':w>0,'grass':(grass>=.9)&(coverage>=.99)&(w>0),'forest':(forest>=.9)&(coverage>=.99)&(w>0)}
    masks['other']=(w>0)&~(masks['grass']|masks['forest'])
    if np.any(masks['grass']&masks['forest']):raise ValueError('Habitat overlap')
    return sh,t,crs,w,masks

def stats(snow,valid,w):
    total=w.sum(); observed=w[valid].sum(); snow_eq=np.sum(w[valid]*snow[valid]/100.)
    return {'coverage_pct':float(100*observed/total),'snow_pct_observed':float(100*snow_eq/observed) if observed else None,'snow_eq_ha':float(snow_eq/10000) if observed else None,'lower_pct':float(100*snow_eq/total),'upper_pct':float(min(100,100*(snow_eq+total-observed)/total))}

def eligible(r,zone,threshold=80):return r[f'{zone}_qa1_coverage_pct']>=threshold-1e-9

def best_by_date(rows,zone):
    best={}
    for r in rows:
        k=r['date']; score=(r[f'{zone}_qa1_coverage_pct'],r[f'{zone}_raw_coverage_pct'],r['product'])
        if k not in best or score>(best[k][f'{zone}_qa1_coverage_pct'],best[k][f'{zone}_raw_coverage_pct'],best[k]['product']):best[k]=r
    return list(best.values())

def summarize(rows,zone):
    best=best_by_date(rows,zone); good=sorted((r for r in best if eligible(r,zone)),key=lambda r:r['date']); gaps=[(dt.date.fromisoformat(b['date'])-dt.date.fromisoformat(a['date'])).days for a,b in zip(good,good[1:]) if a['season']==b['season']]
    winter=[r for r in rows if int(r['date'][5:7]) in [11,12,1,2,3]]; winter_good=[r for r in good if int(r['date'][5:7]) in [11,12,1,2,3]]
    wgaps=[(dt.date.fromisoformat(b['date'])-dt.date.fromisoformat(a['date'])).days for a,b in zip(winter_good,winter_good[1:]) if a['season']==b['season']]
    return {'products':len(rows),'dates':len(best),'qa1_eligible_products':sum(eligible(r,zone) for r in rows),'qa1_eligible_dates':len(good),'raw_eligible_products':sum(r[f'{zone}_raw_coverage_pct']>=80-1e-9 for r in rows),'winter_products':len(winter),'winter_eligible_products':sum(eligible(r,zone) for r in winter),'winter_eligible_dates':len(winter_good),'winter_dates':len(best_by_date(winter,zone)),'mean_qa1_coverage_pct':float(np.mean([r[f'{zone}_qa1_coverage_pct'] for r in rows])),'max_qa1_coverage_pct':max(r[f'{zone}_qa1_coverage_pct'] for r in rows),'median_gap_days_within_season':float(np.median(gaps)) if gaps else None,'max_gap_days_within_season':max(gaps) if gaps else None,'threshold_sensitivity_dates':{str(t):sum(eligible(r,zone,t) for r in best) for t in [70,80,90,95]},'eligible_dates_snow_fraction_ge50':sum(r[f'{zone}_qa1_snow_pct_observed']>=50 for r in good),'eligible_dates_lower_bound_ge50':sum(r[f'{zone}_qa1_lower_pct']>=50 for r in good),'winter_gap_days_median':float(np.median(wgaps)) if wgaps else None,'winter_gap_days_max':max(wgaps) if wgaps else None}

def run(geo,archive,out):
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):raise ValueError('Output must be empty')
    sh,t,crs,w,masks=grid(geo); weights={k:w*m for k,m in masks.items()}; counts=np.zeros((3,*sh),dtype='uint16');rows=[];seen=set()
    with zipfile.ZipFile(archive) as z:
        for n in z.namelist():
            if not n.endswith('.zip'):continue
            season=int(re.search(r'(20\d{2})\.zip$',n).group(1))
            with zipfile.ZipFile(io.BytesIO(z.read(n))) as a:
                for name in a.namelist():
                    p=name.split('/')
                    if len(p)!=3 or p[0]!='FSC' or p[2]!=p[1]+'_FSCOG.tif':continue
                    k=p[1]
                    if k in seen or not k.endswith('_V200'):raise ValueError('Duplicate or unsupported product')
                    seen.add(k); day=dt.datetime.strptime(re.search(r'_(\d{8})T',k).group(1),'%Y%m%d').date().isoformat();prefix='/'.join(p[:2])+'/'+k+'_'
                    def rd(suffix):
                        with MemoryFile(a.read(prefix+suffix+'.tif')) as m,m.open() as d:
                            if (d.shape,d.transform,d.crs)!=(sh,t,crs):raise ValueError('Grid mismatch')
                            return d.read(1),d.read_masks(1)>0
                    snow,ms=rd('FSCOG');q,mq=rd('FSCOG-QA');raw=ms&(snow>=0)&(snow<=100)&masks['all'];qa1=raw&mq&(q>=0)&(q<=1)
                    counts+=np.array([raw,qa1,qa1&(snow>=50)],dtype='uint16')
                    r=dict(product=k,date=day,season=season)
                    for zone,ww in weights.items():
                        for rule,valid in [('raw',raw),('qa1',qa1)]:
                            for key,val in stats(snow,valid&(ww>0),ww).items():r[f'{zone}_{rule}_{key}']=val
                    rows.append(r)
            print(n,len(rows),flush=True)
    if not rows:raise ValueError('Empty archive')
    rows.sort(key=lambda r:(r['date'],r['product']))
    summary=dict(schema=1,version='26.3-open-priority',source_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),products=len(rows),threshold_pct=80,stable_habitat_purity_pct=90,areas_ha={k:float(ww.sum()/10000) for k,ww in weights.items()},zones={k:summarize(rows,k) for k in masks},seasons=[dict(season=s,**{k:summarize([r for r in rows if r['season']==s],k) for k in masks}) for s in sorted({r['season'] for r in rows})],input_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(geo.iterdir()) if p.is_file()},limitations=['historical archive only, not live','stable grass is a conservative subset of open land','QA class is not independent measurement accuracy','dates with products are not snow duration','no inference in missing pixels'])
    (out/'SAZETAK.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False))
    with (out/'FSC-PO-ZONAMA.csv').open('w',encoding='utf-8',newline='') as f:wr=csv.DictWriter(f,fieldnames=list(rows[0]));wr.writeheader();wr.writerows(rows)
    with rasterio.open(out/'FSC-OTVORENE-POVRSINE.tif','w',driver='GTiff',width=sh[1],height=sh[0],count=4,dtype='float32',crs=crs,transform=t,nodata=-9999,compress='deflate') as d:
        zone=np.where(masks['grass'],1,np.where(masks['forest'],2,3));snowfreq=np.divide(counts[2]*100.,counts[1],out=np.full(sh,np.nan),where=counts[1]>0)
        for i,(v,label) in enumerate(zip([zone,counts[0]*100./len(rows),counts[1]*100./len(rows),snowfreq],['habitat_zone_1grass_2forest_3other','raw_observed_pct_all_products','qa1_observed_pct_all_products','snow_ge50_pct_given_qa1_observed']),1):
            d.write(np.where(masks['all']&np.isfinite(v),v,-9999).astype('float32'),i);d.set_band_description(i,label)
    return summary
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--geo',type=Path,required=True);p.add_argument('--archive',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args();run(a.geo,a.archive,a.out)
