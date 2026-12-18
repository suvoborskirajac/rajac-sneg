#!/usr/bin/env python3
"""Length-weighted FSC sampling along public GIS linework (not road conditions)."""
import argparse, datetime as dt, json, math, fcntl
from pathlib import Path
from collections import defaultdict
import numpy as np
from shapely.geometry import shape, mapping, LineString, box
from shapely.ops import transform, unary_union
from pyproj import Transformer
import promene_v247 as v

SOURCE='https://piorajac.rs/gis-rajac/osobine/data/putevi.geojson'
CLASSES=['0–5%','>5–50%','>50–100%','Неосмотрено']

def lines(g):
    if g.is_empty:return
    if g.geom_type=='LineString':yield g
    elif g.geom_type in ('MultiLineString','GeometryCollection'):
        for x in g.geoms:yield from lines(x)

def roads_geo(doc, geo):
    v.require(doc.get('type')=='FeatureCollection' and 'crs' not in doc,'expected RFC7946 WGS84 road FeatureCollection')
    features=doc['features'];v.require(isinstance(features,list) and 0<len(features)<=20000,'empty or excessive roads')
    fwd=Transformer.from_crs(4326,32634,always_xy=True).transform
    domain=transform(fwd,geo); parts=[];vertices=0
    for f in features:
        g=shape(f['geometry']);v.require(g.geom_type in ('LineString','MultiLineString') and g.is_valid and not g.is_empty,'invalid road geometry')
        x0,y0,x1,y1=g.bounds;v.require(19<x0<=x1<22 and 43<y0<=y1<45,'road coordinates outside expected region')
        for l in lines(g):
            vertices+=len(l.coords);v.require(vertices<=500000,'too many vertices')
            v.require(all(len(c)==2 and all(math.isfinite(n) for n in c) for c in l.coords),'expected finite 2D coordinates')
        parts.extend(lines(transform(fwd,g).intersection(domain)))
    # Unique physical linework, exact duplicate/overlapping segments not counted twice.
    net=unary_union(parts);v.require(not net.is_empty and net.length>0,'no road line inside boundary')
    return net,domain,len(features)

def split_edge(p,q,t,width,height):
    """Split at native cell boundaries. Half-open convention: east/south pixel on shared edge."""
    x,y=p; dx=q[0]-x;dy=q[1]-y
    length=math.hypot(dx,dy)
    if length<=1e-10:return
    u=(x-t.c)/20;w=(t.f-y)/20;du=dx/20;dw=-dy/20
    cuts=[0.,1.]
    for a,d in ((u,du),(w,dw)):
        if abs(d)<1e-12:continue
        lo,hi=sorted((a,a+d))
        cuts.extend(k for n in range(math.floor(lo)+1,math.ceil(hi)) if 1e-10<(k:=(n-a)/d)<1-1e-10)
    cuts=sorted(cuts); last=cuts[0]
    for end in cuts[1:]:
        if end-last<=1e-10:continue
        mid=(last+end)/2;col=math.floor(u+mid*du+1e-10);row=math.floor(w+mid*dw+1e-10)
        v.require(0<=row<height and 0<=col<width,'road outside raster grid')
        yield row,col,length*(end-last),[(x+last*dx,y+last*dy),(x+end*dx,y+end*dy)]
        last=end

def sample(net,a,grid,previous=None,threshold=5,make_map=True):
    width,height,t,crs=grid;v.require(a.shape==(height,width),'array/grid mismatch')
    if previous is not None:v.require(previous.shape==a.shape,'comparison grid mismatch')
    ls=[0.]*4;delta=[0.]*5;weighted=0.;before_weight=0.;after_weight=0.;features=[];count=0
    inv=Transformer.from_crs(crs,4326,always_xy=True).transform
    for line in lines(net):
        coords=list(line.coords)
        for p,q in zip(coords,coords[1:]):
            for r,c,m,xy in split_edge(p,q,t,width,height):
                count+=1;v.require(count<=200000,'too many road fragments')
                val=a[r,c];k=3 if not np.isfinite(val) else (0 if val<=5 else 1 if val<=50 else 2);ls[k]+=m
                if k!=3:weighted+=m*float(val)/100
                dclass=None
                if previous is not None:
                    old=previous[r,c]
                    if not np.isfinite(old) or k==3:dclass=4
                    else:
                        diff=val-old;dclass=3 if old==0 and val==0 else 0 if diff>=threshold else 1 if diff<=-threshold else 2
                        before_weight+=m*float(old)/100;after_weight+=m*float(val)/100
                    delta[dclass]+=m
                if make_map:
                    xy2=[[round(vv,7) for vv in inv(*z)] for z in xy]
                    features.append({'type':'Feature','geometry':{'type':'LineString','coordinates':xy2},'properties':{'class':k,'change':dclass}})
    total=sum(ls);v.require(total>0 and abs(total-net.length)<=max(.001,net.length*1e-8),'network length not conserved')
    observed=sum(ls[:3]);out={'total_m':total,'observed_m':observed,'observed_pct':100*observed/total,'unknown_m':ls[3],'mean_fsc_observed_pct':100*weighted/observed if observed else None,'classes_m':ls}
    if previous is not None:
        common=sum(delta[:4]);v.require(abs(sum(delta)-total)<=max(.001,total*1e-8),'change length not conserved');out['change']={'common_m':common,'common_pct':100*common/total,'classes_m':delta,'delta_pp_common':100*(after_weight-before_weight)/common if common else None}
    return out,features

def produce(cat,manifest,roads,road_hash,rasters,geo,clock=None,min_coverage=80,max_cycle_age=18,max_obs_age=72,comparison=None):
    clock=clock or v.now();v.require(0<min_coverage<=100 and 0<max_cycle_age<=72 and 0<max_obs_age<=720,'invalid thresholds')
    v.require(v.HEX.fullmatch(road_hash),'invalid road snapshot hash');by=v.validate_catalog(cat);v.require(manifest['schema']==1 and manifest['boundary_sha256']==v.HASH,'invalid manifest')
    success=v.time(manifest['last_success_utc']);v.require(0<=(clock-success).total_seconds()/3600<=max_cycle_age,'source cycle stale/future')
    bindings={}
    for e in manifest['products']:
        k=e['id'];v.require(k not in bindings and k in by and by[k]['type']=='FSC' and e['revision_sha256']==by[k]['revision_sha256'],'invalid active binding');bindings[k]=e
    obs=lambda e,q:e.get('observations',{}).get(q)
    fsc=sorted([e for e in by.values() if e['type']=='FSC'],key=lambda e:(e['date'],v.interval(obs(e,'raw'))[1] if obs(e,'raw') else dt.datetime.min.replace(tzinfo=v.UTC),e['id']),reverse=True)
    result={'schema':1,'version':'24.8','status':'no_fsc','boundary_sha256':v.HASH,'checked_utc':clock.isoformat(),'source_success_utc':success.isoformat(),'max_cycle_age_hours':max_cycle_age,'max_observation_age_hours':max_obs_age,'min_coverage_pct':min_coverage,'roads_sha256':road_hash,'roads_source':SOURCE,'product':None,'analysis':None}
    if road_hash=='4981c5ace02b5d4c3c524ea12e2ad3cfbade990b94df1d3f9238953ef2698270':
        result.update(roads_source='Архивски пресек 3Д атласа',roads_snapshot_date='2026-11-09',roads_live_verified=False)
    if not fsc:return result
    e=fsc[0];result['product']={k:e[k] for k in ('id','date','revision_sha256')}
    if not obs(e,'raw') or not obs(e,'qa1'):result['status']='latest_unobserved';return result
    if e['id'] not in bindings:result['status']='missing_latest_raster';return result
    rr=v.interval(obs(e,'raw'));qa=v.interval(obs(e,'qa1'));v.require(rr[0]<=qa[0]<=qa[1]<=rr[1]<=clock,'invalid observation interval')
    age=(clock-qa[1]).total_seconds()/3600;result['product']['observation_utc']=obs(e,'qa1');result['observation_age_hours']=age
    raw,g=v.read_layer(rasters,bindings[e['id']]['layers']['raw']);a,g2=v.read_layer(rasters,bindings[e['id']]['layers']['qa1']);v.require(g==g2,'native grid mismatch');keep=np.isfinite(a);v.require(np.all(np.isfinite(raw[keep])) and np.allclose(raw[keep],a[keep],rtol=0,atol=.001),'QA1 not subset of RAW')
    # Area coverage check shared with v24.7, and same official working boundary.
    weights=v.area_weights(geo,g);net,domain,n=roads_geo(roads,geo)
    previous=None;before=None;threshold=5
    if comparison is not None:
        p=comparison.get('pair') or {};old=by.get(p.get('before',{}).get('id'))
        # Optional: v24.7 output must be tied to exactly this catalogue and source cycle.
        v.require(comparison.get('schema')==1 and comparison.get('version')=='24.7' and comparison.get('status') in ('qualified','limited_coverage') and comparison.get('boundary_sha256')==v.HASH and comparison.get('catalog_sha256')==v.sha(v.encode(cat)) and v.time(comparison['source_success_utc'])==success and 0<=(clock-v.time(comparison['checked_utc'])).total_seconds()/3600<=max_cycle_age,'comparison not current/verified')
        v.require(p.get('after',{}).get('id')==e['id'] and p['after']['revision_sha256']==e['revision_sha256'] and old is not None and old['id'] in bindings and old['revision_sha256']==p['before']['revision_sha256'] and old['type']=='FSC','comparison revision mismatch')
        v.require(obs(old,'qa1') is not None and v.interval(obs(old,'qa1'))[1]<qa[0],'comparison acquisition overlap')
        previous,pg=v.read_layer(rasters,bindings[old['id']]['layers']['qa1']);pr,rg=v.read_layer(rasters,bindings[old['id']]['layers']['raw']);v.require(pg==g==rg,'comparison native grid mismatch');valid=np.isfinite(previous);v.require(np.all(np.isfinite(pr[valid])) and np.allclose(pr[valid],previous[valid],rtol=0,atol=.001),'previous QA1 not subset of RAW');threshold=p['threshold_pp'];v.require(0<threshold<=100,'invalid comparison threshold');oldraw=v.interval(obs(old,'raw'));oldqa=v.interval(obs(old,'qa1'));v.require(oldraw[0]<=oldqa[0]<=oldqa[1]<=oldraw[1]<rr[0],'previous observation mismatch');expected=v.sha(v.encode({'algorithm':'24.7.0','before':p['before'],'after':p['after'],'boundary':v.HASH,'threshold':threshold,'raster_sha256':[[bindings[x['id']]['layers'][q]['sha256'] for q in v.RULES] for x in (old,e)]}));v.require(p['id']==expected,'comparison raster binding changed');before={k:old[k] for k in ('id','date','revision_sha256')};before['observation_utc']=obs(old,'qa1');result['comparison']={'before':before,'pair_id':p['id'],'threshold_pp':threshold}
    st,features=sample(net,a,g,previous,threshold)
    result['analysis']=st;result['input_feature_count']=n;result['map']={'type':'FeatureCollection','features':features};result['boundary']=mapping(geo);result['pio_observed_pct']=100*float(weights[keep].sum())/float(weights.sum());result['status']='stale_observation' if age>max_obs_age else 'qualified' if st['observed_pct']>=min_coverage else 'limited_coverage';return result

def run(catalog,manifest,roads_file,rasters,boundary,out,comparison_file=None,**kw):
    out=out.resolve();r=rasters.resolve();v.require('public_html' not in out.parts and 'www' not in out.parts and out!=r and r not in out.parents and out not in r.parents,'output must be private/separate')
    for p in (catalog,manifest,roads_file,boundary,comparison_file):
        if p is not None:v.require(out not in p.resolve().parents,'output overlaps input')
    out.mkdir(parents=True,exist_ok=True,mode=0o700);target=out/'putevi-v248.json'
    with (out/'putevi.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        try:
            b=v.verified(roads_file);result=produce(json.loads(v.verified(catalog)),json.loads(v.verified(manifest)),json.loads(b),v.sha(b),rasters,v.boundary(boundary),comparison=json.loads(v.verified(comparison_file)) if comparison_file else None,**kw)
            v.require(len(v.encode(result))<=20_000_000,'public export too large');v.save_verified(target,result);return result
        except Exception:
            # No stale road map represented as a current one; previous successful JSON retained separately by caller's archive.
            v.save_verified(target,{'schema':1,'version':'24.8','status':'error','boundary_sha256':v.HASH,'checked_utc':v.now().isoformat(),'product':None,'analysis':None});raise

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('catalog','manifest','roads','rasters','boundary','out'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--comparison',type=Path);p.add_argument('--min-coverage',type=float,default=80);p.add_argument('--max-cycle-age',type=float,default=18);p.add_argument('--max-observation-age',type=float,default=72);a=p.parse_args();r=run(a.catalog,a.manifest,a.roads,a.rasters,a.boundary,a.out,a.comparison,min_coverage=a.min_coverage,max_cycle_age=a.max_cycle_age,max_obs_age=a.max_observation_age);print(json.dumps({k:x for k,x in r.items() if k not in ('map','boundary')},ensure_ascii=False))
if __name__=='__main__':main()
