"""Candidate per-product native-grid operational statistics, no network.
Usage: python analiza_proizvoda.py PRODUCT.zip BOUNDARY.geojson OUTPUT_DIRECTORY
The original ZIP is read only. QA rules mirror the historical study; verify
against product-version PUM/ATBD before production. No daily interpolation.
"""
import argparse, hashlib, json, re, zipfile, math
from pathlib import Path, PurePosixPath
from datetime import date, datetime, timezone
import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.features import rasterize
import shapely
from shapely.geometry import shape
from shapely.ops import unary_union, transform
from pyproj import Transformer
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

LAYERS={'FSC':{'FSCOG.tif','FSCTOC.tif','FSCOG-QA.tif','FSCTOC-QA.tif','QAFLAGS.tif','CLD.tif','NDSI.tif','MTD.xml'},'GFSC':{'GF.tif','GF-QA.tif','AT.tif','QAFLAGS.tif','MTD.xml'}}
def require(ok,msg):
    if not ok: raise ValueError(msg)
def sha(b): return hashlib.sha256(b).hexdigest()
def run(package,boundary,out,karte=True):
    gb=boundary.read_bytes();g=unary_union([shape(f['geometry']) for f in json.loads(gb)['features']]);g=transform(Transformer.from_crs(4326,32634,always_xy=True).transform,g)
    require(g.is_valid and abs(g.area/10000-1768.23)<0.05,'Invalid PIO geometry: area differs from confirmed 1768.23 ha');area=g.area/10000
    out.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(package) as z:
        names=z.namelist();require(len(names)==len(set(names)) and len(names)<=16,'Unexpected ZIP entries')
        for i in z.infolist():
            p=PurePosixPath(i.filename);require(not p.is_absolute() and len(p.parts)==1 and '..' not in p.parts and '\\' not in i.filename and i.file_size<100_000_000,'Unsafe ZIP entry')
        m=json.loads(z.read('manifest.json'));k=m['proizvod'];p=m['katalog'];name=p['Name'];require(k in LAYERS and re.fullmatch(r'[A-Za-z0-9_.-]+',name) and '_T34TDP_' in name,'Unknown product')
        require(m['granica_sha256']==sha(gb),'Boundary digest mismatch')
        dt=date.fromisoformat(p['ContentDate']['Start'][:10]);ds=re.search(r'_T34TDP_(\d{8})',name);require(ds is not None and ds[1]==dt.strftime('%Y%m%d'),'Product date mismatch')
        entries={name+'_'+s for s in LAYERS[k]};require({r['datoteka'] for r in m['slojevi']}==entries and len(m['slojevi'])==len(entries),'Missing layer')
        require(set(names)==entries|{'manifest.json','IZVOR.txt'},'Unexpected ZIP content')
        for r in m['slojevi']:require(sha(z.read(r['datoteka']))==r['sha256_izlaza'],'Invalid layer SHA')
        grid=None
        def rd(suffix):
            nonlocal grid
            with MemoryFile(z.read(name+'_'+suffix)) as mem,mem.open() as src:
                res=20 if k=='FSC' else 60
                require(src.crs.to_epsg()==32634 and src.res==(res,res) and src.count==1,'Incorrect CRS/resolution')
                if grid is None:
                    t=src.transform;rr,cc=np.indices(src.shape);left=t.c+cc*t.a;top=t.f+rr*t.e
                    allcells=rasterize([(g,1)],out_shape=src.shape,transform=t,all_touched=True).astype(bool);edge=rasterize([(g.boundary,1)],out_shape=src.shape,transform=t,all_touched=True).astype(bool)
                    w=np.where(allcells,res*res/10000,0.).astype(float);cells=shapely.box(left[edge],top[edge]+t.e,left[edge]+t.a,top[edge]);w[edge]=shapely.area(shapely.intersection(cells,g))/10000
                    require(abs(w.sum()-area)<1e-5,'Grid does not cover entire PIO');grid=(w,t,src.bounds)
                require(src.shape==grid[0].shape and src.transform==grid[1],'Misaligned layers')
                return src.read(1),src.read_masks(1)>0
        a,ma=rd('FSCOG.tif' if k=='FSC' else 'GF.tif');q,mq=rd('FSCOG-QA.tif' if k=='FSC' else 'GF-QA.tif');w,t,b=grid
        raw=ma&(a>=0)&(a<=100)&(w>0);qvalid=mq&(q>=0)&(q<=3)
        if k=='GFSC':
            f,mf=rd('QAFLAGS.tif');at,mat=rd('AT.tif');age=(dt-date(1970,1,1)).days-at.astype(np.int64)//86400
            opt=mf&((f&128)==0)&mat&(at>0)&(age>=0);fresh=opt&(age<=3)
            rules={'raw':raw,'fresh3':raw&fresh,'qa2':raw&fresh&qvalid&(q<=2),'qa1':raw&fresh&qvalid&(q<=1),'qa1_age1':raw&opt&(age<=1)&qvalid&(q<=1),'qa1_age5':raw&opt&(age<=5)&qvalid&(q<=1)}
        else: rules={'raw':raw,'qa2':raw&qvalid&(q<=2),'qa1':raw&qvalid&(q<=1)}
        result=[]
        for rule,mask in rules.items():
            v=float(w[mask].sum());s=float((w[mask]*a[mask]).sum()/100) if v else None
            row=dict(pravilo=rule,valid_ha=v,valid_pct=100*v/area,snow_ha=s,snow_pct_valid=100*s/v if v else None,lower_pct_total=100*s/area if v else None,upper_pct_total=100*(s+area-v)/area if v else None,statut='validno' if v else 'nema_validnih_piksela')
            # Дорада лабораторије (дец. 2026): удео без поузданог осматрања и старост GFSC осматрања.
            row['bez_osmatranja_pct']=100-100*v/area
            if k=='GFSC':
                mm=mask&mat&(at>0)&(age>=0)&(w>0)
                if mm.any():
                    ag=age[mm].astype(float);ww=w[mm];o=np.argsort(ag);cw=np.cumsum(ww[o])/ww.sum()
                    row['starost_dana']={'medijana':float(ag[o][np.searchsorted(cw,.5)]),'p90':float(ag[o][np.searchsorted(cw,.9)]),'max':float(ag.max()),'udeo_do_1_dan_pct':float(100*ww[ag<=1].sum()/ww.sum())}
                else: row['starost_dana']=None
            result.append(row)
        actual={}
        for rule,mask in rules.items():
            if not mask.any(): actual[rule]=None;continue
            if k=='FSC':actual[rule]={'start_utc':p['ContentDate']['Start'],'end_utc':p['ContentDate'].get('End') or p['ContentDate']['Start'],'source':'ContentDate'}
            else:
                mask=mask&mat&(at>0)&(age>=0)
                actual[rule]={'start_utc':datetime.fromtimestamp(int(at[mask].min()),timezone.utc).isoformat(),'end_utc':datetime.fromtimestamp(int(at[mask].max()),timezone.utc).isoformat(),'source':'AT'} if mask.any() else None
        payload={'schema_version':1,'proizvod':k,'datum_proizvoda':dt.isoformat(),'product_id':p['Id'],'naziv':name,'granica_sha256':sha(gb),'area_ha':area,'rezolucija_m':20 if k=='FSC' else 60,'publication_utc':p.get('PublicationDate'),'modification_utc':p.get('ModificationDate'),'osmatranja_utc_po_pravilu':actual,'upozorenje':'FSC/GFSC процена; нема новог осматрања сваког дана. GFSC старост зависи од пиксела. QA правила верификовати за верзију производа.','statistika':result}
        (out/'statistika.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        # Слојеви за интерактивни атлас: 0–100 снежна фракција, 254 изван ПИО, 255 нема поузданог осматрања.
        for rule in ('raw','qa1'):
            lay=np.where(w>0,np.where(rules[rule],np.clip(a,0,100),255),254).astype('uint8')
            with rasterio.open(out/f'sloj_{rule}.tif','w',driver='GTiff',height=lay.shape[0],width=lay.shape[1],count=1,dtype='uint8',crs='EPSG:32634',transform=t,nodata=254,compress='deflate') as dst: dst.write(lay,1)
        if not karte: return payload
        plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10})
        for rule in ('raw','qa1'):
            masked=np.where(rules[rule],a,np.nan);fig,ax=plt.subplots(figsize=(10,4.4),layout='constrained');im=ax.imshow(masked,extent=(b.left,b.right,b.bottom,b.top),cmap='Blues',vmin=0,vmax=100,interpolation='nearest')
            for poly in ([g] if g.geom_type=='Polygon' else g.geoms): ax.plot(*poly.exterior.xy,color='#28343e',lw=.7)
            ax.set(xlim=(g.bounds[0]-250,g.bounds[2]+250),ylim=(g.bounds[1]-250,g.bounds[3]+250),title=f'ПИО Рајац • {dt:%d.%m.%Y.} • {k} • '+('пре QA филтра' if rule=='raw' else 'строга контрола квалитета'),xlabel='UTM 34N — исток (km)',ylabel='север (km)');ax.xaxis.set_major_formatter(FuncFormatter(lambda x,p:f'{x/1000:.0f}'));ax.yaxis.set_major_formatter(FuncFormatter(lambda x,p:f'{x/1000:.1f}'));fig.colorbar(im,ax=ax,label='Снежна фракција (%)');fig.text(.5,.01,'Необојене површине: нема прихваћених осматрања. Извор: Copernicus CLMS.',ha='center',fontsize=8);fig.savefig(out/f'karta_{rule}.png',dpi=130);plt.close(fig)
        return payload
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('package',type=Path);p.add_argument('boundary',type=Path);p.add_argument('output',type=Path);a=p.parse_args();run(a.package,a.boundary,a.output)
