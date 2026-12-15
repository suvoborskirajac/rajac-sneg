from pathlib import Path
import json,re,base64,sys,hashlib
import numpy as np,pandas as pd,rasterio,shapely
from shapely.geometry import shape
from shapely.ops import unary_union,transform
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_origin
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
from matplotlib.colors import BoundaryNorm
from html import escape
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path('/mnt/data'); out=root/'RAJAC-TOPOKLIMA'; out.mkdir(exist_ok=True)
base=root/'RAJAC-DESET-SEZONA'
if not base.exists(): base=root
source=root/'files/Osuncanost_po_pikselima_PIO_Rajac.html'
if not source.exists(): source=out/'Osuncanost_po_pikselima_PIO_Rajac.html'
s=source.read_text(); d=json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>',s,re.S)[1]); pos=np.frombuffer(base64.b64decode(d['pos']),'<u2'); h,w=d['h'],d['w']; x0,y0=d['origin']; step=d['step']; assert step==30 and len(np.unique(pos))==d['pixels']; t30=from_origin(x0,y0,step,step)
vals={}
for k,v in d['layers'].items():
 a=np.full(h*w,np.nan);a[pos]=np.frombuffer(base64.b64decode(v),'<f4');vals[k]=a.reshape(h,w)
# geolocation check against encoded geographic centers
lon=np.frombuffer(base64.b64decode(d['lon']),'<u2')/1e5+20;lat=np.frombuffer(base64.b64decode(d['lat']),'<u2')/1e5+44
xx,yy=Transformer.from_crs(4326,32634,always_xy=True).transform(lon,lat); ex=x0+(pos%w+.5)*30;ey=y0-(pos//w+.5)*30; assert max(np.hypot(xx-ex,yy-ey))<1
geo=json.loads((base/'granica_PIO.geojson').read_text());g=transform(Transformer.from_crs(4326,32634,always_xy=True).transform,unary_union([shape(f['geometry']) for f in geo['features']])); assert g.is_valid; area=g.area/10000
# Partition only for area integration; no interpolation or inferred 10 m observations.
L,B,R,T=g.bounds; left=np.floor(L/10)*10;right=np.ceil(R/10)*10;bottom=np.floor(B/10)*10;top=np.ceil(T/10)*10; shape10=(int((top-bottom)/10),int((right-left)/10));t10=from_origin(left,top,10,10)
inside=rasterize([(g,1)],out_shape=shape10,transform=t10,all_touched=True).astype(bool); edges=rasterize([(g.boundary,1)],out_shape=shape10,transform=t10,all_touched=True).astype(bool);rr,cc=np.indices(shape10);X=left+10*(cc+.5);Y=top-10*(rr+.5); W=np.where(inside,.01,0.);cells=shapely.box(X[edges]-5,Y[edges]-5,X[edges]+5,Y[edges]+5);W[edges]=shapely.area(shapely.intersection(cells,g))/10000;assert abs(W.sum()-area)<1e-5
mask=W>0; x=X[mask];y=Y[mask];weights=W[mask]
def at(a,t):
 c=np.floor((x-t.c)/t.a).astype(int);r=np.floor((y-t.f)/t.e).astype(int);assert np.all((r>=0)&(c>=0)&(r<a.shape[0])&(c<a.shape[1]));return a[r,c]
def read(name):
 with rasterio.open(base/(name+'.tif')) as r:
  assert r.crs.to_epsg()==32634;return at(r.read(1,masked=True).astype(float).filled(np.nan),r.transform)
# Reconstructed aspect only where all four neighboring DEM cells exist, not claimed as original aspect layer.
elev=vals['elevation'];dy,dx=np.gradient(elev,30,30);aspect=(np.degrees(np.arctan2(-dx,dy))+360)%360;derived_slope=np.degrees(np.arctan(np.hypot(dx,dy))); aspect[(~np.isfinite(elev))|(vals['slope']<5)|(derived_slope<3)]=np.nan
# potential radiation is daily representative value, not observed energy
vals['winter_energy']=(31*vals['energy12']+31*vals['energy01']+28*vals['energy02'])/90; vals['aspect_derived']=aspect
p={k:at(v,t30) for k,v in vals.items()}; covered=np.isfinite(p['elevation']);print('area',area,'terrain',weights[covered].sum(),'aspect',weights[np.isfinite(p['aspect_derived'])].sum(),flush=True)
metrics={k:read(k) for k in ['scd_10sezona','qa3_10sezona','nobs_10sezona','FSC_raw_ucestalost50','FSC_qa1_ucestalost50','FSC_raw_broj_datuma','FSC_qa1_broj_datuma','GFSC_raw_ucestalost50','GFSC_qa1_ucestalost50','GFSC_raw_broj_datuma','GFSC_qa1_broj_datuma']}
# threshold is explicit exploratory sensitivity choice; no time-series inference
for k,n in [('FSC',10),('GFSC',30)]:
 for r in ['raw','qa1']:
  v=metrics[f'{k}_{r}_ucestalost50']; v[metrics[f'{k}_{r}_broj_datuma']<n]=np.nan

def avg(a,m):
 m=m&np.isfinite(a);return float(np.average(a[m],weights=weights[m])) if m.any() else np.nan

def stats(m):
 z={'povrsina_ha':float(weights[m].sum())};
 for k,a in metrics.items():
  z[k]=avg(a,m)
  if 'ucestalost' in k: z[k+'_podrska_pct']=float(100*weights[m&np.isfinite(a)].sum()/weights[m].sum()) if m.any() else np.nan
 return z
classes=[]
def groups(key,edges,labels):
 a=p[key]; ids=np.digitize(a,edges[1:-1]);
 for i,label in enumerate(labels):classes.append(dict(faktor=key,klasa=label,**stats(np.isfinite(a)&(ids==i))))
groups('elevation',[-np.inf,450,550,650,750,np.inf],['испод 450','450–550','550–650','650–750','750 и више'])
groups('slope',[-np.inf,5,10,20,30,np.inf],['испод 5°','5–10°','10–20°','20–30°','30° и више'])
groups('winter',[-np.inf,2,4,6,8,np.inf],['испод 2 h','2–4 h','4–6 h','6–8 h','8 h и више'])
groups('winter_energy',[-np.inf,1,2,3,4,np.inf],['испод 1','1–2','2–3','3–4','4 и више'])
a=p['aspect_derived']; sec=np.floor(((a+22.5)%360)/45);dirs=['С','СИ','И','ЈИ','Ј','ЈЗ','З','СЗ'];
for i,label in enumerate(dirs):classes.append(dict(faktor='aspect_derived',klasa=label,**stats(np.isfinite(a)&(sec==i))))
# 30 m original GIS and derived aspect layers, no fabricated vegetation
for k in ['elevation','slope','winter','winter_energy','aspect_derived']:
 a=vals[k];
 with rasterio.open(out/(k+'.tif'),'w',driver='GTiff',height=h,width=w,count=1,dtype='float32',crs='EPSG:32634',transform=t30,nodata=-9999,compress='deflate') as r:r.write(np.where(np.isfinite(a),a,-9999).astype('float32'),1)
df=pd.DataFrame(classes); df.to_csv(out/'topoklimatske_klase.csv',index=False,encoding='utf-8-sig');pd.DataFrame([{'faktor':'svi',**stats(np.ones(len(weights),bool))}]).to_csv(out/'ukupno.csv',index=False,encoding='utf-8-sig')
# matched high/low solar groups within elevation bands (descriptive, not causal)
rows=[]
for lo,hi in [(450,550),(550,650),(650,750),(750,900)]:
 m=(p['elevation']>=lo)&(p['elevation']<hi)&np.isfinite(p['winter_energy']);
 for label,sub in [('мање од 2',p['winter_energy']<2),('3 и више',p['winter_energy']>=3)]:rows.append(dict(visinska_zona=f'{lo}–{hi}',zracenje=label,**stats(m&sub)))
matched=pd.DataFrame(rows);matched.to_csv(out/'zracenje_unutar_visinskih_zona.csv',index=False,encoding='utf-8-sig')
# combined map: 30m terrain descriptors cross-tab; terrain classification only, not model prediction
z=np.digitize(vals['elevation'],[550,750]);u=np.digitize(vals['winter_energy'],[2,3]);combo=np.where(np.isfinite(elev),1+z*3+u,np.nan); vals['combo']=combo
with rasterio.open(out/'topoklimatske_zone.tif','w',driver='GTiff',height=h,width=w,count=1,dtype='uint8',crs='EPSG:32634',transform=t30,nodata=0,compress='deflate') as r:r.write(np.nan_to_num(combo).astype('uint8'),1)
cp=at(combo,t30);rows=[]
for i in range(1,10):rows.append(dict(zona=i,visina=['испод 550','550–750','750 и више'][(i-1)//3],zracenje=['испод 2','2–3','3 и више'][(i-1)%3],**stats(cp==i)))
pd.DataFrame(rows).to_csv(out/'kombinovane_zone.csv',index=False,encoding='utf-8-sig')
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'figure.dpi':130,'axes.spines.top':False,'axes.spines.right':False})
labels={'elevation':('Надморска висина','m','terrain'),'slope':('Нагиб терена','°','YlOrBr'),'winter':('Директно Сунце на зимски солстициј','h','YlOrRd'),'winter_energy':('Потенцијално директно зрачење — децембар–фебруар','kWh/m² по моделском дану','YlOrRd'),'aspect_derived':('Експозиција изведена из постојећег DEM-а','° од севера','twilight'),'combo':('Комбиноване висинско-соларне зоне','ознака зоне (табела)','tab10')}
for k,(title,unit,cmap) in labels.items():
 fig,ax=plt.subplots(figsize=(10,4.5),layout='constrained');kw={'vmin':.5,'vmax':9.5} if k=='combo' else ({'vmin':0,'vmax':360} if k=='aspect_derived' else {});im=ax.imshow(vals[k],extent=[x0,x0+w*30,y0-h*30,y0],cmap=cmap,interpolation='nearest',**kw)
 for poly in ([g] if g.geom_type=='Polygon' else g.geoms):ax.plot(*poly.exterior.xy,color='#303030',lw=.65)
 ax.set(xlim=(L-220,R+220),ylim=(B-220,T+220),title=title+' • 30 m',xlabel='UTM 34N — исток (km)',ylabel='север (km)');ax.xaxis.set_major_formatter(FuncFormatter(lambda x,p:f'{x/1000:.0f}'));ax.yaxis.set_major_formatter(FuncFormatter(lambda x,p:f'{x/1000:.1f}'));ax.annotate('С',xy=(.96,.94),xytext=(.96,.76),xycoords='axes fraction',ha='center',arrowprops=dict(arrowstyle='-|>'));ax.plot([L,L+1000],[B-100]*2,color='black',lw=3);ax.text(L+500,B-70,'1 km',ha='center',fontsize=8);cb=fig.colorbar(im,ax=ax,label=unit,shrink=.8); 
 if k=='combo':cb.set_ticks(np.arange(1,10))
 fig.savefig(out/(k+'.png'));plt.close(fig)
for key,title in [('elevation','Надморска висина (m)'),('slope','Нагиб терена'),('winter','Осунчаност на зимски солстициј'),('winter_energy','Зимско потенцијално директно зрачење (kWh/m² по моделском дану)'),('aspect_derived','Изведена експозиција')]:
 q=df[df.faktor==key];fig,axs=plt.subplots(2,1,figsize=(10,6.5),layout='constrained');ix=np.arange(len(q));axs[0].bar(ix-.18,q['FSC_qa1_ucestalost50'],width=.36,label='FSC 20 m');axs[0].bar(ix+.18,q['GFSC_qa1_ucestalost50'],width=.36,label='GFSC 60 m');axs[0].set(ylabel='условна учесталост (%)',xticks=ix,xticklabels=q.klasa,title=title+' — снежна фракција ≥50%, QA 0–1');axs[0].legend();axs[1].bar(ix-.18,q['FSC_qa1_ucestalost50_podrska_pct'],width=.36,label='FSC');axs[1].bar(ix+.18,q['GFSC_qa1_ucestalost50_podrska_pct'],width=.36,label='GFSC');axs[1].set(ylabel='подржана површина класе (%)',xticks=ix,xticklabels=q.klasa,ylim=(0,105),title='Подршка: ≥10 FSC / ≥30 GFSC прихваћених датума по пикселу');fig.savefig(out/('graf_'+key+'.png'));plt.close(fig)
meta={'izvor':source.name,'izvor_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'povrsina_ha':area,'teren_ha':float(weights[covered].sum()),'ekspozicija_ha':float(weights[np.isfinite(p['aspect_derived'])].sum()),'pixel_count':len(pos),'max_geolocation_error_m':float(max(np.hypot(xx-ex,yy-ey))),'aspekt_metod':'centralne razlike DEM 30 m; izostavljene ivice i nagibi <5° (izvorni) ili <3° (izvedeni)','zracenje':'ponderisani srednji potencijalni direktni dnevni iznos za decembar, januar, februar (31,31,28); nije merenje','support':'FSC >=10, GFSC >=30 prihvacenih datuma; originalne QA maske; uslovna frekvencija, ne kalendarska verovatnoca','snow_area_method':'exact area integration on 10m common subdivision, no resampling or interpolation','limitations':'descriptive, no significance or causal effect; source data differ in resolution and temporal sampling; vegetation not included'}
(out/'metapodaci.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2));print(df[['faktor','klasa','povrsina_ha','scd_10sezona','qa3_10sezona','FSC_qa1_ucestalost50','FSC_qa1_ucestalost50_podrska_pct','GFSC_qa1_ucestalost50','GFSC_qa1_ucestalost50_podrska_pct']].round(2).to_string(index=False));print('MATCHED',matched[['visinska_zona','zracenje','povrsina_ha','FSC_qa1_ucestalost50','GFSC_qa1_ucestalost50','GFSC_qa1_ucestalost50_podrska_pct']].round(2).to_string(index=False));print(meta)
