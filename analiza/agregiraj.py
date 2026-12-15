"""Aggregate only verified ACTIVE per-product JSONs exported by the server ledger.
Input: directory with one JSON per active product/revision (no stale revisions).
CLI: python agregiraj.py INPUT_DIR OUTPUT_DIR --start 2026-09-01 --end 2026-12-16
End exclusive. No fabricated snow/no-data; FSC and GFSC always separate.
"""
import argparse,csv,json,math
from pathlib import Path
from datetime import date,timedelta
from collections import defaultdict
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

def write_csv(path,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

def run(src,out,start,end,threshold=80.):
    if start>=end or not 0<threshold<=100:raise ValueError('Invalid period/threshold')
    out.mkdir(parents=True,exist_ok=True); by=defaultdict(list);ids=set();names=set();boundaries=set();rules={'FSC':['raw','qa1'],'GFSC':['raw','qa1']}
    for f in sorted(src.glob('*.json')):
        p=json.loads(f.read_text());k=p['proizvod'];dt=date.fromisoformat(p['datum_proizvoda'])
        if not start<=dt<end:continue
        if k not in rules or p['product_id'] in ids or p['naziv'] in names:raise ValueError('Duplicate or unknown ACTIVE product; repair server ledger')
        ids.add(p['product_id']);names.add(p['naziv']);boundaries.add(p['granica_sha256'])
        for r in p['statistika']:
            if r['pravilo'] in rules[k]:
                by[k,dt,r['pravilo']].append((p,r))
    if len(boundaries)>1:raise ValueError('Multiple boundaries; reprocess before comparison')
    rows=[];d=start
    while d<end:
        for k,rs in rules.items():
            for rule in rs:
                candidates=by[k,d,rule];p,r=min(candidates,key=lambda x:(-x[1]['valid_pct'],x[0]['naziv'])) if candidates else ({},{})
                cov=r.get('valid_pct');status='nema_proizvoda' if cov is None else 'nema_validnih' if cov<=0 else 'nedovoljna_pokrivenost' if cov<threshold else 'prihvatljiva_pokrivenost'
                rows.append({'datum':d.isoformat(),'sezona':f'{d.year if d.month>=9 else d.year-1}/{d.year+1 if d.month>=9 else d.year}','mesec':d.strftime('%Y-%m'),'proizvod':k,'pravilo':rule,'broj_kandidata':len(candidates),'izabrani_naziv':p.get('naziv'),'status':status,**{f:r.get(f) for f in ('valid_ha','valid_pct','snow_ha','snow_pct_valid','lower_pct_total','upper_pct_total')}})
        d+=timedelta(days=1)
    write_csv(out/'dnevni_kalendar.csv',rows)
    def aggregate(field):
        grouped=defaultdict(list)
        for r in rows:grouped[r[field],r['proizvod'],r['pravilo']].append(r)
        results=[]
        for (period,k,rule),rr in sorted(grouped.items()):
            accepted=[r for r in rr if r['status']=='prihvatljiva_pokrivenost'];withdata=[r for r in rr if r['valid_pct'] is not None];snow=[r['snow_pct_valid'] for r in accepted if r['snow_pct_valid'] is not None]
            results.append({field:period,'proizvod':k,'pravilo':rule,'broj_kalendarskih_dana_u_intervalu':len(rr),'dani_sa_proizvodom':len(withdata),'dani_sa_validnim':sum(r['valid_pct']>0 for r in withdata),'dani_pokrivenost_ge_prag':len(accepted),'prag_validne_povrsine_pct':threshold,'srednja_validna_povrsina_pct_dani_sa_proizvodom':sum(r['valid_pct'] for r in withdata)/len(withdata) if withdata else None,'srednja_snezna_frakcija_pct_validne_povrsine_samo_prihvaceni_datumi':sum(snow)/len(snow) if snow else None,'max_snezna_frakcija_pct_validne_povrsine_samo_prihvaceni_datumi':max(snow) if snow else None})
        return results
    months,seasons=aggregate('mesec'),aggregate('sezona');write_csv(out/'mesecni_pregled.csv',months);write_csv(out/'sezonski_pregled.csv',seasons)
    (out/'index.json').write_text(json.dumps({'schema_version':1,'start':str(start),'end_exclusive':str(end),'boundary_sha256':next(iter(boundaries),None),'threshold_pct':threshold,'active_products':len(ids),'days':(end-start).days,'daily':rows,'monthly':months,'seasonal':seasons,'note':'Условни просеци само за прихваћене датуме; нису климатолошки просек свих дана нити број снежних дана. Извор: Copernicus CLMS.'},ensure_ascii=False,allow_nan=False),encoding='utf-8')
    for k in rules:
        fig,ax=plt.subplots(figsize=(11,4),layout='constrained')
        for rule in rules[k]:
            r=[x for x in rows if x['proizvod']==k and x['pravilo']==rule];dates=[date.fromisoformat(x['datum']) for x in r];values=[x['snow_pct_valid'] if x['status']=='prihvatljiva_pokrivenost' else math.nan for x in r];ax.plot(dates,values,'.-',label=rule)
        ax.set(title=f'ПИО Рајац — {k} — дневне процене',ylabel='Снежна фракција валидне површине (%)',ylim=(0,100));ax.legend();fig.autofmt_xdate();fig.savefig(out/f'graf_{k}.png',dpi=120);plt.close(fig)
    return rows,months,seasons
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('input',type=Path);p.add_argument('output',type=Path);p.add_argument('--start',required=True,type=date.fromisoformat);p.add_argument('--end',required=True,type=date.fromisoformat);p.add_argument('--threshold',type=float,default=80);a=p.parse_args();run(a.input,a.output,a.start,a.end,a.threshold)
