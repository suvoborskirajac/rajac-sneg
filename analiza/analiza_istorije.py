from pathlib import Path
import zipfile,json,hashlib,re,sys
from collections import defaultdict,Counter
from datetime import date
import numpy as np,pandas as pd,rasterio,shapely
from rasterio.io import MemoryFile
from shapely.geometry import shape
from shapely.ops import unary_union,transform
from pyproj import Transformer
from rasterio.features import rasterize
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path('/mnt/data'); out=Path(sys.argv[2]) if len(sys.argv)>2 else root/'RAJAC-DESET-SEZONA';out.mkdir(parents=True,exist_ok=True)
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'axes.spines.top':False,'axes.spines.right':False,'figure.dpi':130})
checks=[];annual=[];daily=[];grids={};stacks=defaultdict(list);sums={};geo0=None
expected={'FSC':{'CLD.tif','FSCOG.tif','FSCOG-QA.tif','FSCTOC.tif','FSCTOC-QA.tif','NDSI.tif','QAFLAGS.tif','MTD.xml'},'GFSC':{'AT.tif','GF.tif','GF-QA.tif','QAFLAGS.tif','MTD.xml'},'SP':{'SCD.tif','SCD-QA.tif','SCO.tif','SCO-QA.tif','SCM.tif','SCM-QA.tif','NOBS.tif','QAFLAGS.tif','MTD.xml'}}
def rd(z,p):
 with MemoryFile(z.read(p)) as m,m.open() as r:
  assert r.crs.to_epsg()==32634 and r.count==1
  res=int(r.res[0]);assert res in (20,60) and r.res==(res,res)
  if res not in grids:
   t=r.transform;y,x=np.indices(r.shape);left=t.c+x*t.a;top=t.f+y*t.e
   allcells=rasterize([(g,1)],out_shape=r.shape,transform=t,all_touched=True).astype(bool)
   edges=rasterize([(g.boundary,1)],out_shape=r.shape,transform=t,all_touched=True).astype(bool)
   w=np.where(allcells,res*res/10000,0.).astype(float)
   cells=shapely.box(left[edges],top[edges]+t.e,left[edges]+t.a,top[edges]);w[edges]=shapely.area(shapely.intersection(cells,g))/10000
   assert abs(w.sum()-area)<1e-5,(w.sum(),area)
   grids[res]=(w,t,r.bounds)
  w,t,b=grids[res];assert r.shape==w.shape and r.transform==t
  return r.read(1),r.read_masks(1)>0,w

def calc(a,m,w):
 v=w[m].sum();s=(w[m]*a[m]).sum()/100 if v else np.nan
 return [v,100*v/area,s,100*s/v if v else np.nan,100*s/area if v else np.nan,100*(s+area-v)/area if v else np.nan]
for yr in range(2016,2026):
 p=root/f'RAJAC-SNEG-{yr}.zip';season=f'{yr}/{yr+1}';days=(date(yr+1,9,1)-date(yr,9,1)).days
 with zipfile.ZipFile(p) as z:
  names=z.namelist();done=json.loads(z.read('USPESNO.json'));manifest=[json.loads(s) for s in z.read('manifest.jsonl').splitlines()];paths={r['datoteka'] for r in manifest};assert len(names)==len(set(names)) and done['sezona']==season and done['datoteke']==len(manifest)==len(paths);assert set(names)==paths|{'USPESNO.json','manifest.jsonl','granica_radna.geojson','granica_meta.json'}
  assert all(hashlib.sha256(z.read(r['datoteka'])).hexdigest()==r['sha256_izlaza'] for r in manifest)
  geo=z.read('granica_radna.geojson')
  if geo0 is None:
   geo0=geo;g=transform(Transformer.from_crs(4326,32634,always_xy=True).transform,unary_union([shape(f['geometry']) for f in json.loads(geo)['features']]));assert g.is_valid;area=g.area/10000;(out/'granica_PIO.geojson').write_bytes(geo)
  assert geo==geo0
  prods=defaultdict(dict)
  for n in paths:
   k,prod,f=n.split('/');assert f.startswith(prod+'_');prods[k,prod][f[len(prod)+1:]]=n
  assert len(prods)==done['proizvodi'];assert all(set(layers)==expected[k] for (k,_),layers in prods.items())
  counts=Counter(k for k,_ in prods);checks.append(dict(sezona=season,FSC=counts['FSC'],GFSC=counts['GFSC'],SP=counts['SP'],proizvodi=len(prods),datoteke=len(manifest),rasteri=sum(n.endswith('.tif') for n in paths),preuzeto_bajtova=done['preuzeto_bajtova'],zip_bajtova=p.stat().st_size,sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
  sp=next(l for (k,_),l in prods.items() if k=='SP');a,ma,w=rd(z,sp['SCD.tif']);q,mq,_=rd(z,sp['SCD-QA.tif']);n,mn,_=rd(z,sp['NOBS.tif']);sco,ms,_=rd(z,sp['SCO.tif']);scm,mm,_=rd(z,sp['SCM.tif']);v=ma&(a<=days)&(w>0);va=w[v].sum();nv=v&mn&(n<=days);on=v&ms&mm&(sco<days)&(scm<days)&(a>=60)
  s=dict(sezona=season,dani=days,valid_ha=va,mean_scd=(w[v]*a[v]).sum()/va,max_scd=int(a[v].max()),zero_ha=w[v&(a==0)].sum(),positive_ha=w[v&(a>0)].sum(),nobs_mean=(w[nv]*n[nv]).sum()/w[nv].sum(),onset_melt_ha=w[on].sum(),scd_lt60_ha=w[v&(a<60)].sum());s.update({f'qa{i}_ha':w[v&mq&(q==i)].sum() for i in range(4)});annual.append(s)
  for key,ar in [('scd',np.where(v,a,np.nan)),('qa3',np.where(v&mq,q==3,np.nan)),('nobs',np.where(nv,n,np.nan)),('onset',np.where(v,on,np.nan))]:stacks[key].append(ar)
  for kind,layer,qual,res in [('FSC','FSCOG','FSCOG-QA',20),('GFSC','GF','GF-QA',60)]:
   perdate={}
   for (k,prod),ls in sorted(prods.items()):
    if k!=kind:continue
    ds=re.search(r'_T34TDP_(\d{8})',prod)[1];dt=date(int(ds[:4]),int(ds[4:6]),int(ds[6:]));assert date(yr,9,1)<=dt<date(yr+1,9,1)
    a,ma,w=rd(z,ls[layer+'.tif']);q,mq,_=rd(z,ls[qual+'.tif']);raw=ma&(a<=100)&(w>0);qvalid=mq&(q<=3)
    if kind=='GFSC':
     f,mf,_=rd(z,ls['QAFLAGS.tif']);at,mat,_=rd(z,ls['AT.tif']);age=(dt-date(1970,1,1)).days-at.astype(np.int64)//86400;opt=mf&((f&128)==0)&mat&(at>0)&(age>=0);fresh=opt&(age<=3);rules={'raw':raw,'fresh3':raw&fresh,'qa2':raw&fresh&qvalid&(q<=2),'qa1':raw&fresh&qvalid&(q<=1),'qa1_age1':raw&opt&(age<=1)&qvalid&(q<=1),'qa1_age5':raw&opt&(age<=5)&qvalid&(q<=1)}
    else:rules={'raw':raw,'qa2':raw&qvalid&(q<=2),'qa1':raw&qvalid&(q<=1)}
    for rule,m in rules.items():
     vals=calc(a,m,w);daily.append([season,kind,dt.isoformat(),prod,rule,*vals])
     if rule in ('raw','qa1'):
      key=(dt,rule);old=perdate.get(key)
      if old is None or vals[0]>old[0]:perdate[key]=(vals[0],m.copy(),(m&(a>=50)).copy())
   for rule in ('raw','qa1'):
    c=np.zeros(w.shape,np.uint32);sn=np.zeros_like(c)
    for (dt,r),(_,m,h) in perdate.items():
     if r==rule:c+=m;sn+=h
    key=(kind,rule);sums.setdefault(key,[np.zeros_like(c),np.zeros_like(c)]);sums[key][0]+=c;sums[key][1]+=sn
  print(season,counts,'SCD',round(s['mean_scd'],2),'QA3%',round(100*s['qa3_ha']/area,2),flush=True)
c=pd.DataFrame(checks);a=pd.DataFrame(annual);d=pd.DataFrame(daily,columns=['sezona','proizvod','datum','product_id','pravilo','valid_ha','valid_pct','snow_ha','snow_pct_valid','lower_pct_total','upper_pct_total']);day=d.sort_values(['valid_ha','product_id'],ascending=[False,True]).drop_duplicates(['sezona','proizvod','datum','pravilo']).sort_values(['sezona','proizvod','pravilo','datum'])
for df,name in [(c,'inventar_arhiva'),(a,'godisnja_fenologija'),(d,'dnevni_proizvodi'),(day,'dnevni_datumi')]:df.to_csv(out/(name+'.csv'),index=False,encoding='utf-8-sig')
ss=[]
for (season,k,r),x in day.groupby(['sezona','proizvod','pravilo']):
 good=x[x.valid_pct>=80];ss.append(dict(sezona=season,proizvod=k,pravilo=r,datumi=len(x),validni=int((x.valid_ha>0).sum()),pokrivenost50=int((x.valid_pct>=50).sum()),pokrivenost80=len(good),pokrivenost95=int((x.valid_pct>=95).sum()),max_valid_pct=x.valid_pct.max(),sneg_datumi80=int((good.snow_ha>0).sum()),najveca_snezna_povrsina_ha80=good.snow_ha.max(),datum_maksimuma80=good.loc[good.snow_ha.idxmax(),'datum'] if good.snow_ha.notna().any() else None))
s=pd.DataFrame(ss);s.to_csv(out/'sezonska_kontrola.csv',index=False,encoding='utf-8-sig')
month=day.assign(mesec=day.datum.str[:7],good=day.valid_pct>=80);month['snow80']=month.snow_pct_valid.where(month.good);month.groupby(['sezona','proizvod','pravilo','mesec']).agg(datumi=('datum','size'),pokrivenost80=('good','sum'),prosecna_snezna_frakcija_validnih=('snow80','mean')).reset_index().to_csv(out/'mesecna_kontrola.csv',index=False,encoding='utf-8-sig')
def outputmap(arr,res,name,title,label,vmax=None,cmap='Blues'):
 w,t,b=grids[res];arr=np.where(w>0,arr,np.nan)
 with rasterio.open(out/(name+'.tif'),'w',driver='GTiff',height=w.shape[0],width=w.shape[1],count=1,dtype='float32',crs='EPSG:32634',transform=t,nodata=-9999,compress='deflate') as r:r.write(np.where(np.isfinite(arr),arr,-9999).astype('float32'),1)
 fig,ax=plt.subplots(figsize=(10,4.3),layout='constrained');im=ax.imshow(arr,extent=[b.left,b.right,b.bottom,b.top],cmap=cmap,vmin=0,vmax=vmax,interpolation='nearest')
 for poly in ([g] if g.geom_type=='Polygon' else g.geoms):ax.plot(*poly.exterior.xy,color='#28343e',lw=.6)
 ax.set(xlim=(g.bounds[0]-250,g.bounds[2]+250),ylim=(g.bounds[1]-250,g.bounds[3]+250),title=title,xlabel='UTM 34N — исток (km)',ylabel='север (km)');ax.xaxis.set_major_formatter(FuncFormatter(lambda x,p:f'{x/1000:.0f}'));ax.yaxis.set_major_formatter(FuncFormatter(lambda x,p:f'{x/1000:.1f}'));ax.annotate('С',xy=(.96,.91),xytext=(.96,.74),xycoords='axes fraction',ha='center',arrowprops=dict(arrowstyle='-|>'));ax.plot([g.bounds[0],g.bounds[0]+1000],[g.bounds[1]-100]*2,color='black',lw=3);ax.text(g.bounds[0]+500,g.bounds[1]-65,'1 km',ha='center',fontsize=8);fig.colorbar(im,ax=ax,label=label,shrink=.8);fig.savefig(out/(name+'.png'));plt.close(fig)
for key,title,label in [('scd','Средња алгоритамска процена трајања снега, 2016–2026.','дани'),('qa3','Удео сезона са најнижом оценом квалитета SP','%'),('nobs','Средњи годишњи број осматрања за SP','број дана'),('onset','Удео сезона са доступним почетком и крајем снега','%')]:
 stack=np.stack(stacks[key]);n=np.isfinite(stack).sum(axis=0);avg=np.divide(np.nansum(stack,axis=0),n,out=np.full(n.shape,np.nan),where=n>0);avg*=100 if key in ('qa3','onset') else 1;outputmap(avg,20,key+'_10sezona',title,label,100 if key in ('qa3','onset') else None,'viridis' if key!='scd' else 'Blues')
for i,arr in enumerate(stacks['scd']):outputmap(arr,20,f'SP_{2016+i}',f'SP • {2016+i}/{2017+i}. — алгоритамска процена','дани',max(float(np.nanmax(x)) for x in stacks['scd']))
for (k,r),(cnt,snow) in sums.items():
 res=20 if k=='FSC' else 60;freq=np.divide(100.*snow,cnt,out=np.full(cnt.shape,np.nan),where=cnt>0);desc='без QA' if r=='raw' else 'QA 0–1';outputmap(cnt,res,f'{k}_{r}_broj_datuma',f'{k} — број датума са валидним пикселом ({desc})','дани',None,'viridis');outputmap(freq,res,f'{k}_{r}_ucestalost50',f'{k} — условна учесталост снежне фракције ≥50% ({desc})','%',100)
fig,ax=plt.subplots(figsize=(10,4),layout='constrained');ax.bar(a.sezona,a.mean_scd);ax.set(title='Годишња алгоритамска процена SP — није потврђено трајање снега',ylabel='дани');ax.tick_params(axis='x',rotation=35);fig.savefig(out/'graf_SCD.png');plt.close(fig)
fig,ax=plt.subplots(figsize=(10,4),layout='constrained');bottom=np.zeros(len(a))
for i in range(4):
 y=100*a[f'qa{i}_ha']/area;ax.bar(a.sezona,y,bottom=bottom,label=f'QA {i}');bottom+=y
ax.set(title='Оцене квалитета годишњег трајања снега',ylabel='% територије',ylim=(0,100.1));ax.legend(ncol=4,loc='lower center');ax.tick_params(axis='x',rotation=35);fig.savefig(out/'graf_QA.png');plt.close(fig)
fig,ax=plt.subplots(figsize=(10,4.2),layout='constrained');x=np.arange(10)
for j,(k,r) in enumerate([('FSC','raw'),('FSC','qa1'),('GFSC','raw'),('GFSC','qa1')]):
 p=s[(s.proizvod==k)&(s.pravilo==r)].set_index('sezona').reindex(a.sezona);ax.bar(x+(j-1.5)*.19,p.pokrivenost80,width=.19,label=k+' '+('без QA' if r=='raw' else 'QA 0–1'))
ax.set(xticks=x,xticklabels=a.sezona,title='Датуми са најмање 80% валидне површине ПИО',ylabel='број датума');ax.tick_params(axis='x',rotation=35);ax.legend(ncol=2);fig.savefig(out/'graf_dnevna_QA.png');plt.close(fig)
print('TOTAL',c.select_dtypes('number').sum().to_dict(),flush=True);print(a.to_string(index=False),flush=True);print(s.groupby(['proizvod','pravilo'])[['datumi','pokrivenost50','pokrivenost80','sneg_datumi80']].sum().to_string(),flush=True)
