from pathlib import Path
import json,re,base64,io,zipfile,hashlib,sys
import numpy as np,pandas as pd,rasterio
from rasterio.io import MemoryFile
from rasterio.warp import reproject,Resampling
from rasterio.features import rasterize
from rasterio.transform import from_origin
from shapely.geometry import shape,Polygon
from shapely.ops import transform,unary_union
from pyproj import Transformer
from PIL import Image
import matplotlib;matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from matplotlib.ticker import FuncFormatter
from matplotlib.patches import Patch
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path('/mnt/data');out=root/'RAJAC-VEGETACIJA';out.mkdir(exist_ok=True);base=root/'RAJAC-DESET-SEZONA';topo=root/'RAJAC-TOPOKLIMA'
def source(n):
 p=root/'files'/n;return p if p.exists() else out/n
def png(s):return np.array(Image.open(io.BytesIO(base64.b64decode(s.split(',')[1]))).convert('RGB'))
ps=source('Karta_proleca_Rajac_2017-2024.html');gs=source('Travnjaci_i_pasnjaci_Rajca_2017-2024.html');s=gs.read_text();gd=json.loads(re.search(r'id="study-data">(.*?)</script>',s,re.S)[1]);gl=json.loads(re.search(r'id="study-layers">(.*?)</script>',s,re.S)[1]);a=png(gl['base']);pl=json.loads(re.search(r'const layers = (\{.*?\});',ps.read_text(),re.S)[1]);hab=png(pl['typical'])[:,:,1];assert hab.shape==a.shape[:2];assert (hab==1).sum()==52254 and (hab==2).sum()==105134;assert np.array_equal(hab==1,(a[:,:,0]>0)&(a[:,:,1]==8));assert np.array_equal(hab!=3,a[:,:,0]>0);assert all(np.array_equal(png(v)[:,:,1],hab) for v in pl.values())
g=unary_union([shape(f['geometry']) for f in json.loads((base/'granica_PIO.geojson').read_text())['features']]);g3035=transform(Transformer.from_crs(4326,3035,always_xy=True).transform,g);g=transform(Transformer.from_crs(4326,32634,always_xy=True).transform,g);b=Polygon(gd['boundary'][0]).bounds;x0=round((g3035.bounds[0]-10*b[0])/10)*10;y0=round((g3035.bounds[3]+10*b[1])/10)*10;t10=from_origin(x0,y0,10,10);assert (x0,y0)==(5133360,2395110);diff=int(np.count_nonzero(rasterize([(g3035,1)],out_shape=hab.shape,transform=t10).astype(bool)!=(hab!=3)));assert diff<=10
with rasterio.open(base/'GFSC_qa1_broj_datuma.tif') as r:T=r.transform;H,W=r.shape;crs=r.crs
inside=rasterize([(g,1)],out_shape=(H,W),transform=T).astype(bool);edge=rasterize([(g.boundary,1)],out_shape=(H,W),transform=T,all_touched=True).astype(bool);interior=inside&~edge
def project(v,t,src_crs,nodata=None):
 ar=np.full((H,W),np.nan,np.float32);reproject(v.astype('float32'),ar,src_transform=t,src_crs=src_crs,src_nodata=nodata,dst_transform=T,dst_crs=crs,dst_nodata=np.nan,resampling=Resampling.average);return ar
def readproject(p):
 with rasterio.open(p) as r:return project(r.read(1,masked=True).astype(float).filled(np.nan),r.transform,r.crs,np.nan)
shares=[project((hab==i).astype(float),t10,3035) for i in [1,2]];terr={k:readproject(topo/(k+'.tif')) for k in ['elevation','slope','winter_energy','winter']};complete=interior.copy()
for v in terr.values():complete &= np.isfinite(v)
def classes(p):
 c=np.zeros((H,W),np.uint8);c[complete&(shares[0]>=p)]=1;c[complete&(shares[1]>=p)]=2;return c
rr,cc=np.indices((H,W));xx=T.c+60*(cc+.5);yy=T.f-60*(rr+.5)
strata=np.stack([np.floor(xx/1000),np.floor(yy/1000),np.floor(terr['elevation']/50),np.digitize(terr['slope'],[5,10,20,30]),np.floor(terr['winter_energy']/.5)],axis=-1);strata=np.nan_to_num(strata,nan=-9999).astype(int);_,ids=np.unique(strata.reshape(-1,5),axis=0,return_inverse=True);ids=ids.reshape(H,W);N=ids.max()+1
plans={}
for p in [.8,.9,.95]:
 c=classes(p);inds=[np.flatnonzero(c.ravel()==i) for i in [1,2]];sid=[ids.ravel()[ix] for ix in inds];counts=[np.bincount(s,minlength=N) for s in sid];eligible=(counts[0]>=3)&(counts[1]>=3);plans[p]=(c,inds,sid,counts,eligible)
def measure(a,p):
 c,inds,sid,counts,eligible=plans[p];vals=[a.ravel()[ix] for ix in inds];good=[np.isfinite(v) for v in vals];valid=[np.bincount(s[m],minlength=N) for s,m in zip(sid,good)];snow=[np.bincount(s[m],weights=v[m],minlength=N) for s,m,v in zip(sid,good,vals)];pair=eligible&(valid[0]>=3)&(valid[1]>=3)&(valid[0]>=.5*counts[0])&(valid[1]>=.5*counts[1]);wt=np.minimum(valid[0],valid[1])[pair];mg=snow[0][pair]/valid[0][pair];mf=snow[1][pair]/valid[1][pair]
 return dict(grass_n=int(good[0].sum()),forest_n=int(good[1].sum()),grass_coverage=100*good[0].mean(),forest_coverage=100*good[1].mean(),grass_mean=float(np.mean(vals[0][good[0]])) if good[0].any() else np.nan,forest_mean=float(np.mean(vals[1][good[1]])) if good[1].any() else np.nan,matched_strata=int(pair.sum()),matched_cells_per_class=int(wt.sum()),matched_grass=float(np.average(mg,weights=wt)) if wt.size else np.nan,matched_forest=float(np.average(mf,weights=wt)) if wt.size else np.nan,delta_matched=float(np.average(mf-mg,weights=wt)) if wt.size else np.nan)
rows=[]; metrics={}
for k in ['scd_10sezona','qa3_10sezona','nobs_10sezona']+[f'{k}_{r}_broj_datuma' for k in ['FSC','GFSC'] for r in ['raw','qa1']]:metrics[k]=readproject(base/(k+'.tif'))
# Frequency at the native snow grid, enforce minimum observed dates before spatial aggregation.
for k,n in [('FSC',10),('GFSC',30)]:
 for r in ['raw','qa1']:
  f=f'{k}_{r}_ucestalost50'
  with rasterio.open(base/(f+'.tif')) as a,rasterio.open(base/(f'{k}_{r}_broj_datuma.tif')) as c:
   v=a.read(1,masked=True).astype(float).filled(np.nan);v[c.read(1)<n]=np.nan
   # require at least two-thirds spatial support at 60m, without treating missing observations as zeros
   v2=project(v,a.transform,a.crs,np.nan);support=project(np.isfinite(v).astype(float),a.transform,a.crs);v2[support<2/3]=np.nan;metrics[f]=v2
for k,v in terr.items():metrics[k]=v
for k,v in metrics.items():
 for p in plans:rows.append(dict(metric=k,purity=p,**measure(v,p)))
df=pd.DataFrame(rows);df.to_csv(out/'poredjenje_vegetacije.csv',index=False,encoding='utf-8-sig')
annual=[]
for y in range(2016,2026):
 with zipfile.ZipFile(root/f'RAJAC-SNEG-{y}.zip') as z:
  def rd(suffix):
   n=next(n for n in z.namelist() if n.startswith('SP/') and n.endswith(suffix));
   with MemoryFile(z.read(n)) as m,m.open() as r:return r.read(1,masked=True).astype(float).filled(np.nan),r.transform,r.crs
  a,t,c=rd('_SCD.tif');q,_,_=rd('_SCD-QA.tif');a[a>366]=np.nan;qa=np.where(np.isfinite(a)&(q>=0)&(q<=3),100*(q==3),np.nan)
  for k,v in [('SCD',a),('QA3',qa)]:annual.append(dict(sezona=f'{y}/{y+1}',metric=k,**measure(project(v,t,c,np.nan),.9)))
a=pd.DataFrame(annual);a.to_csv(out/'godisnja_poredjenja.csv',index=False,encoding='utf-8-sig')
meta=dict(source_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [ps,gs]},source_grid='EPSG:3035 10 m',origin=[x0,y0],source_mask_difference_pixels=diff,source_grass_pixels=int((hab==1).sum()),source_forest_pixels=int((hab==2).sum()),source_other_pixels=int((hab==0).sum()),comparison_grid='EPSG:32634 60 m',purity={str(p):{'grass_cells':len(v[1][0]),'forest_cells':len(v[1][1]),'matched_strata':int(v[4].sum()),'grass_matched_cells':int(v[3][0][v[4]].sum()),'forest_matched_cells':int(v[3][1][v[4]].sum())} for p,v in plans.items()},warning='Static 2017–2024 stable habitat masks; not annual habitat classification. Area averaging to common 60m grid; matched on 50m elevation, slope classes, winter radiation 0.5 kWh/m² and 1km blocks, >=3 cells/group and >=50% finite cells. Descriptive spatial comparisons, NOT same-date pairing or causal inference. Source origin reconstructed and checked against boundary. Original snow resolution retained in source archives.')
(out/'metapodaci.json').write_text(json.dumps(meta,indent=2,ensure_ascii=False));print(json.dumps(meta,ensure_ascii=False));print(df[df.purity==.9][['metric','grass_mean','forest_mean','grass_coverage','forest_coverage','matched_strata','matched_grass','matched_forest','delta_matched']].to_string(index=False));print(a[['sezona','metric','grass_mean','forest_mean','delta_matched']].to_string(index=False))
cls=plans[.9][0]
for name,ar,tr,epsg,nodata in [('stabilna_vegetacija_10m',hab,t10,3035,3),('uporedive_povrsine_60m',cls,T,32634,0),('upareni_tereni_60m',np.where(plans[.9][4][ids],cls,0),T,32634,0)]:
 with rasterio.open(out/(name+'.tif'),'w',driver='GTiff',height=ar.shape[0],width=ar.shape[1],count=1,dtype='uint8',crs=f'EPSG:{epsg}',transform=tr,nodata=nodata,compress='deflate') as r:r.write(ar,1)
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'figure.dpi':140,'axes.spines.top':False,'axes.spines.right':False})
def mapfig(ar,tr,geom,title,name):
 h,w=ar.shape;fig,ax=plt.subplots(figsize=(10,4.6),layout='constrained');col=ListedColormap(['#e2e5e5','#d3a63b','#286a55']);col.set_bad('#ffffff');ax.imshow(ar,extent=[tr.c,tr.c+tr.a*w,tr.f+tr.e*h,tr.f],cmap=col,vmin=0,vmax=2,interpolation='nearest')
 for poly in ([geom] if geom.geom_type=='Polygon' else geom.geoms):ax.plot(*poly.exterior.xy,color='#364956',lw=.6)
 L,B,R,U=geom.bounds;ax.set(xlim=(L-150,R+150),ylim=(B-150,U+150),title=title,xlabel='Исток (km)',ylabel='Север (km)');ax.xaxis.set_major_formatter(FuncFormatter(lambda x,p:f'{x/1000:.0f}'));ax.yaxis.set_major_formatter(FuncFormatter(lambda x,p:f'{x/1000:.1f}'));ax.legend(handles=[Patch(color='#d3a63b',label='Стабилни травњаци'),Patch(color='#286a55',label='Стабилне листопадне шуме'),Patch(color='#e2e5e5',label='Остало / није издвојено')],loc='upper center',bbox_to_anchor=(.5,-.17),ncol=3,frameon=False);ax.plot([L,L+1000],[B-65]*2,color='#263746',lw=2.5);ax.text(L+500,B-40,'1 km',ha='center',fontsize=8);fig.savefig(out/(name+'.png'));plt.close(fig)
mapfig(np.where(hab==3,np.nan,hab),t10,g3035,'Стабилни типови вегетације 2017–2024. • изворна мрежа 10 m','stabilna_vegetacija_10m');mapfig(np.where(inside,cls,np.nan),T,g,'Упоредиве површине: ≥90% једног типа • мрежа 60 m','uporedive_povrsine_60m');mapfig(np.where(inside,np.where(plans[.9][4][ids],cls,0),np.nan),T,g,'Терени за просторно стратификовано поређење • 60 m','upareni_tereni_60m')
for name,keys,title,unit in [('graf_osmatranja',[f'{k}_{r}_broj_datuma' for k in ['FSC','GFSC'] for r in ['raw','qa1']],'Број датума са валидним осматрањем • десет сезона','датуми по ћелији'),('graf_ucestalost',[f'{k}_{r}_ucestalost50' for k in ['FSC','GFSC'] for r in ['raw','qa1']],'Условна учесталост снежне фракције ≥50%','% прихваћених датума')]:
 q=df[df.purity==.9].set_index('metric').loc[keys];x=np.arange(4);fig,axs=plt.subplots(1,2,figsize=(11,4.3),layout='constrained',sharey=True)
 for ax,pre,ttl in [(axs[0],'','Сви издвојени терени'),(axs[1],'matched_','Упоредиви топоклиматски терени')]:
  ax.bar(x-.18,q['grass_mean'] if not pre else q[pre+'grass'],.36,label='Травњаци');ax.bar(x+.18,q['forest_mean'] if not pre else q[pre+'forest'],.36,label='Шуме');ax.set(xticks=x,xticklabels=['FSC\nбез QA','FSC\nQA 0–1','GFSC\nбез QA','GFSC\nQA 0–1'],title=ttl,ylabel=unit);ax.legend()
 fig.suptitle(title);fig.savefig(out/(name+'.png'));plt.close(fig)
for key,name,unit,title in [('SCD','graf_godisnji_scd','дани','Годишња алгоритамска процена трајања — није потврђено трајање'),('QA3','graf_godisnji_qa','%','Удео најниже оцене квалитета годишње процене')]:
 q=a[a.metric==key];x=np.arange(len(q));fig,ax=plt.subplots(figsize=(10,4.5),layout='constrained');ax.plot(x,q.grass_mean,'o-',label='Травњаци');ax.plot(x,q.forest_mean,'o-',label='Шуме');ax.set(xticks=x,xticklabels=q.sezona,ylabel=unit,title=title);ax.tick_params(axis='x',rotation=35);ax.legend();fig.savefig(out/(name+'.png'));plt.close(fig)
