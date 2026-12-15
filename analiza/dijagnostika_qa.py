"""Дијагностика осмотрености после строге контроле квалитета (QA 0–1), само читање.

Зашто: у архиви новембар–април највећа осмотреност ПИО после строгог QA је око 36 % (FSC)
и 38 % (GFSC), а пре QA 100 %. Овај скрипт на изворним растерима сваког производа раздваја
узроке: шума (Copernicus снижава квалитет FSCOG према густини крошњи), ниско Сунце за
топографску корекцију, облаци, старост GFSC осматрања.

Copernicus HR-S&I ATBD: CI(FSCTOC) = max(0, 100 − (30 FT + 50 FL + 25 FC + 25 FW)),
CI(FSCOG) = max(0, CI(FSCTOC) − 80 × TCD); квалитет 0: CI > 75, 1: CI > 50, 2: CI > 25, 3: остало.
Зато FSCOG-QA ≤ 1 захтева густину крошњи испод 62,5 % и без ниског Сунца (FL сам даје CI = 50 → класа 2).

Употреба:
  python analiza/dijagnostika_qa.py paket RAJAC-SNEG-2019.zip 2019 GRANICA.geojson IZLAZ.json
  python analiza/dijagnostika_qa.py baza ledger.sqlite IZLAZ.json
Не пише растере; излаз је мали JSON.
"""
import json, sqlite3, sys, zipfile
from collections import defaultdict
from datetime import date
from pathlib import PurePosixPath
import numpy as np

ZIMA = ('11', '12', '01', '02', '03', '04')


def tezine(g, shape, t, res):
    import shapely
    from rasterio.features import rasterize
    sve = rasterize([(g, 1)], out_shape=shape, transform=t, all_touched=True).astype(bool)
    ivica = rasterize([(g.boundary, 1)], out_shape=shape, transform=t, all_touched=True).astype(bool)
    rr, cc = np.indices(shape)
    left, top = t.c + cc * t.a, t.f + rr * t.e
    w = np.where(sve, res * res / 10000, 0.).astype(float)
    cel = shapely.box(left[ivica], top[ivica] + t.e, left[ivica] + t.a, top[ivica])
    w[ivica] = shapely.area(shapely.intersection(cel, g)) / 10000
    return w


def paket(zp, godina, granica, izlaz):
    import rasterio
    from rasterio.io import MemoryFile
    from shapely.geometry import shape
    from shapely.ops import transform, unary_union
    from pyproj import Transformer
    g = unary_union([shape(f['geometry']) for f in json.load(open(granica, encoding='utf-8'))['features']])
    g = transform(Transformer.from_crs(4326, 32634, always_xy=True).transform, g)
    W, unija, redovi = {}, {}, []
    with zipfile.ZipFile(zp) as z:
        proizvodi = sorted({(PurePosixPath(n).parts[0], PurePosixPath(n).parts[1]) for n in z.namelist()
                            if len(PurePosixPath(n).parts) == 3 and PurePosixPath(n).parts[0] in ('FSC', 'GFSC')})

        def rd(k, naziv, sloj):
            with MemoryFile(z.read(f'{k}/{naziv}/{naziv}_{sloj}.tif')) as m, m.open() as s:
                return s.read(1), s.read_masks(1) > 0, s.transform

        for k, naziv in proizvodi:
            d = naziv.split('_T34TDP_')[1][:8]
            dt = date(int(d[:4]), int(d[4:6]), int(d[6:]))
            if dt.strftime('%m') not in ZIMA:
                continue
            a, ma, t = rd(k, naziv, 'FSCOG' if k == 'FSC' else 'GF')
            if k not in W:
                W[k] = tezine(g, a.shape, t, 20 if k == 'FSC' else 60)
            w = W[k]
            P = w.sum()
            pct = lambda m: round(float(100 * w[m].sum() / P), 2)
            raw = ma & (a <= 100) & (w > 0)
            q, mq, _ = rd(k, naziv, 'FSCOG-QA' if k == 'FSC' else 'GF-QA')
            f, mf, _ = rd(k, naziv, 'QAFLAGS')
            qa1 = raw & mq & (q <= 1)
            r = {'sezona': f'{godina}/{godina + 1}', 'datum': dt.isoformat(), 'vrsta': k, 'naziv': naziv,
                 'raw_pct': pct(raw), 'qa_le1_pct': pct(qa1), 'qa0_pct': pct(raw & mq & (q == 0)),
                 'qa2_pct': pct(raw & mq & (q == 2)), 'qa3_pct': pct(raw & mq & (q == 3)),
                 'nisko_sunce_pct': pct(raw & mf & ((f & 1) > 0)), 'tangenta_pct': pct(raw & mf & ((f & 2) > 0)),
                 'krosnje_iznad_90_pct': pct(raw & mf & ((f & 8) > 0)), 'tankI_oblaci_pct': pct(raw & mf & ((f & 16) > 0))}
            if k == 'FSC':
                tq, mt, _ = rd(k, naziv, 'FSCTOC-QA')
                toc1 = raw & mt & (tq <= 1)
                r['toc_qa_le1_pct'] = pct(toc1)
                r['izgubljeno_zbog_krosnji_pct'] = pct(toc1 & ~qa1)          # врх крошњи добар, тло лоше: само шума
                r['izgubljeno_zbog_sunca_pct'] = pct(raw & ~toc1)            # лош квалитет већ на врху крошњи
                strogo = qa1
            else:
                at, mat, _ = rd(k, naziv, 'AT')
                age = (dt - date(1970, 1, 1)).days - at.astype(np.int64) // 86400
                svez = mf & ((f & 128) == 0) & mat & (at > 0) & (age >= 0) & (age <= 3)
                strogo = qa1 & svez
                r['radar_pct'] = pct(raw & mf & ((f & 64) > 0))
                r['svez_do_3_dana_pct'] = pct(raw & svez)
                r['strogo_pravilo_pct'] = pct(strogo)
            u = unija.setdefault(k, {'strogo_ikad': np.zeros(w.shape, bool), 'raw_ikad': np.zeros(w.shape, bool)})
            u['strogo_ikad'] |= strogo
            u['raw_ikad'] |= raw
            redovi.append(r)
    sazetak = {}
    for k, u in unija.items():
        w = W[k]
        P = w.sum()
        rk = [r for r in redovi if r['vrsta'] == k]
        kljuc = 'qa_le1_pct' if k == 'FSC' else 'strogo_pravilo_pct'
        naj = max(rk, key=lambda r: r[kljuc])
        sazetak[k] = {'proizvoda': len(rk), 'max_raw_pct': max(r['raw_pct'] for r in rk), 'max_strogo_pct': naj[kljuc],
                      'datum_max_strogo': naj['datum'],
                      'povrsina_ikad_strogo_pct': round(float(100 * w[u['strogo_ikad']].sum() / P), 2),
                      'povrsina_ikad_raw_pct': round(float(100 * w[u['raw_ikad']].sum() / P), 2)}
    out = {'sezona': f'{godina}/{godina + 1}', 'meseci': 'novembar-april', 'sazetak': sazetak, 'proizvodi': redovi}
    json.dump(out, open(izlaz, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    for k, s in sazetak.items():
        print('QA', out['sezona'], k, json.dumps(s, ensure_ascii=False))
    for k in ('FSC', 'GFSC'):
        rk = [r for r in redovi if r['vrsta'] == k and r['raw_pct'] >= 80]
        if rk:
            sr = {x: round(float(np.mean([r[x] for r in rk if x in r])), 1) for x in rk[0] if x.endswith('_pct')}
            print('QA-PROSEK', out['sezona'], k, 'datuma sa raw>=80:', len(rk), json.dumps(sr, ensure_ascii=False))


def baza(sqlite, izlaz):
    """Из јединствене базе: највећа строга осмотреност по врсти (нов.–апр.) и поновљен пример зиме 2019/20."""
    db = sqlite3.connect(sqlite)
    db.row_factory = sqlite3.Row
    po = defaultdict(list)
    for r in db.execute("SELECT vrsta, datum, naziv, statistika FROM proizvodi WHERE aktivna=1 AND stanje='arhivirano' "
                        "AND statistika IS NOT NULL AND vrsta IN ('FSC','GFSC') ORDER BY datum, naziv"):
        s = json.loads(r['statistika'])
        p = {x['pravilo']: x for x in s['statistika']}
        po[r['vrsta']].append({'datum': r['datum'], 'naziv': r['naziv'], 'raw': p.get('raw'), 'qa1': p.get('qa1')})
    out = {'max_novembar_april': {}, 'primer_2019_2020': {}}
    for k, rows in po.items():
        z = [r for r in rows if r['datum'][5:7] in ZIMA and r['qa1']]
        naj = max(z, key=lambda r: r['qa1']['valid_pct'])
        najr = max(z, key=lambda r: r['raw']['valid_pct'])
        out['max_novembar_april'][k] = {'qa1_max_pct': round(naj['qa1']['valid_pct'], 2), 'qa1_datum': naj['datum'],
                                        'raw_max_pct': round(najr['raw']['valid_pct'], 2), 'proizvoda': len(z)}
        print('BAZA-MAX', k, json.dumps(out['max_novembar_april'][k], ensure_ascii=False))
    # пример 2019/20: FSC пре строгог QA, осмотреност ≥ 80 %, размак ≤ 14 дана
    fsc = [r for r in po['FSC'] if '2019-09-01' <= r['datum'] < '2020-09-01' and r['raw'] and r['raw']['valid_pct'] >= 80]
    for ime, dani in (('cela_sezona', None), ('novembar_april', ZIMA)):
        x = [r for r in fsc if dani is None or r['datum'][5:7] in dani]
        dan = {}
        for r in x:  # више осматрања истог дана: узима се оно са највише осмотрене површине
            if r['datum'] not in dan or r['raw']['valid_pct'] > dan[r['datum']]['raw']['valid_pct']:
                dan[r['datum']] = r
        d = [dan[k] for k in sorted(dan)]
        parovi = []
        for a, b in zip(d, d[1:]):
            razmak = (date.fromisoformat(b['datum']) - date.fromisoformat(a['datum'])).days
            if razmak <= 14:
                parovi.append({'od': a['datum'], 'do': b['datum'], 'razmak_dana': razmak,
                               'sneg_od_pct': round(a['raw']['snow_pct_valid'], 2), 'sneg_do_pct': round(b['raw']['snow_pct_valid'], 2),
                               'promena_pp': round(b['raw']['snow_pct_valid'] - a['raw']['snow_pct_valid'], 2)})
        klase = {}
        for prag in (1, 2, 5, 10):
            klase[f'prag_{prag}_pp'] = {'smanjenje': sum(p['promena_pp'] < -prag for p in parovi),
                                         'neodredjeno': sum(abs(p['promena_pp']) <= prag for p in parovi),
                                         'povecanje': sum(p['promena_pp'] > prag for p in parovi)}
        out['primer_2019_2020'][ime] = {'prihvaceni_datumi': len(d), 'proizvoda': len(x), 'parovi': len(parovi),
                                        'klase_po_pragu': klase, 'spisak_parova': parovi}
        print('PRIMER-2019/20', ime, 'datumi', len(d), 'proizvoda', len(x), 'parovi', len(parovi), json.dumps(klase))
    json.dump(out, open(izlaz, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if sys.argv[1] == 'paket':
        paket(sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5])
    else:
        baza(sys.argv[2], sys.argv[3])
