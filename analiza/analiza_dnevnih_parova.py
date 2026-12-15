# Reuse tested geometry and matching functions from vegetation analysis.
from pathlib import Path
from datetime import date
exec(Path(__file__).with_name('analiza_vegetacije.py').read_text().split('rows=[]; metrics={}')[0])
with rasterio.open(base/'FSC_qa1_broj_datuma.tif') as r:T20=r.transform;H20,W20=r.shape
assert T.c==T20.c and T.f-T20.f==20 and H*3-H20==2 and W*3-W20==2
def agg20(a,valid):
 aa=np.zeros((H*3,W*3),np.float32);vv=np.zeros_like(aa);aa[1:1+H20,:W20]=np.where(valid,a,0);vv[1:1+H20,:W20]=valid;ns=vv.reshape(H,3,W,3).sum((1,3));su=aa.reshape(H,3,W,3).sum((1,3));return np.divide(su,ns,out=np.full((H,W),np.nan,np.float32),where=ns>=6)
def rd(z,kind,prod,layer):
 with MemoryFile(z.read(f'{kind}/{prod}/{prod}_{layer}.tif')) as m,m.open() as r:return r.read(1),r.read_masks(1)>0
# Use one preselected product per date and rule. Compare only on common date within matched strata.
daily=pd.read_csv(base/'dnevni_datumi.csv',encoding='utf-8-sig');daily=daily[daily.pravilo.isin(['raw','qa1'])&daily.datum.str[5:7].isin(['12','01','02','03'])];rows=[]
for y in range(2016,2026):
 with zipfile.ZipFile(root/f'RAJAC-SNEG-{y}.zip') as z:
  for (kind,prod),q in daily[daily.sezona==f'{y}/{y+1}'].groupby(['proizvod','product_id']):
   dt=date.fromisoformat(q.datum.iloc[0]);a,m=rd(z,kind,prod,'FSCOG' if kind=='FSC' else 'GF');qa,mq=rd(z,kind,prod,'FSCOG-QA' if kind=='FSC' else 'GF-QA');raw=m&(a<=100);qual=raw&mq&(qa<=1)
   if kind=='GFSC':
    flags,mf=rd(z,kind,prod,'QAFLAGS');at,mat=rd(z,kind,prod,'AT');age=(dt-date(1970,1,1)).days-at.astype(np.int64)//86400;qual &= mf&((flags&128)==0)&mat&(at>0)&(age>=0)&(age<=3)
   for rule in q.pravilo:
    v=raw if rule=='raw' else qual;ar=agg20(a,v) if kind=='FSC' else np.where(v,a,np.nan)
    for p in plans:rows.append(dict(sezona=f'{y}/{y+1}',datum=dt.isoformat(),proizvod=kind,pravilo=rule,purity=p,**measure(ar,p)))
 print('season',y,len(rows),flush=True)
df=pd.DataFrame(rows);df.to_csv(out/'dnevni_zimski_parovi.csv',index=False,encoding='utf-8-sig');summary=[]
for (k,r,p),q in df.groupby(['proizvod','pravilo','purity']):
 s=q[q.matched_strata>=3];ss=s[(s.matched_grass>0)|(s.matched_forest>0)];summary.append(dict(proizvod=k,pravilo=r,purity=p,datumi=len(q),grass_coverage=q.grass_coverage.mean(),forest_coverage=q.forest_coverage.mean(),matched_dates=len(s),snow_dates=len(ss),median_delta=s.delta_matched.median(),mean_delta=s.delta_matched.mean(),snow_mean_delta=ss.delta_matched.mean(),median_matched_cells=s.matched_cells_per_class.median()))
s=pd.DataFrame(summary);s.to_csv(out/'zimski_parovi_sazetak.csv',index=False,encoding='utf-8-sig');print(s.to_string(index=False),flush=True)
q=s[s.purity==.9];x=np.arange(len(q));labels=[f'{k}\n'+('без QA' if r=='raw' else 'QA 0–1') for k,r in zip(q.proizvod,q.pravilo)];plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'figure.dpi':140,'axes.spines.top':False,'axes.spines.right':False});fig,ax=plt.subplots(figsize=(9,4.5),layout='constrained');ax.bar(x-.18,q.grass_coverage,.36,label='Травњаци');ax.bar(x+.18,q.forest_coverage,.36,label='Листопадне шуме');ax.set(xticks=x,xticklabels=labels,ylim=(0,100),ylabel='Средња валидна површина (%)',title='Зимска доступност снежних осматрања • децембар–март');ax.legend();fig.savefig(out/'graf_zimska_pokrivenost.png');plt.close(fig)
fig,ax=plt.subplots(figsize=(9,4.5),layout='constrained');ax.bar(x-.18,q.datumi,.36,label='Датуми производа');ax.bar(x+.18,q.matched_dates,.36,label='Датуми са ≥3 упоредиве групе');ax.set(xticks=x,xticklabels=labels,ylabel='Број датума',title='Могућност упоредиве анализе истог датума');ax.legend();fig.savefig(out/'graf_uporedivi_datumi.png');plt.close(fig)
