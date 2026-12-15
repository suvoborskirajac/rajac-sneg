"""Увоз историјске архиве 2016–2026 у јединствену базу, без поновног преузимања.

Годишњи пакет RAJAC-SNEG-<година>.zip (са GitHub-а или са сервера) садржи исечене
изворне слојеве сваког производа (FSC/<назив>/..., GFSC/<назив>/...) и manifest.jsonl
са SHA-256 сваке датотеке. За сваки FSC и GFSC производ плочице T34TDP овај модул
склапа исти производни пакет какав прави оперативни ток и покреће исту анализу
(analiza/analiza_proizvoda.py, за годишњи SP analiza/analiza_sp.py), тако да историјска и оперативна статистика буду
непосредно упоредиве.

Излаз за једну сезону:
  istorija-<YYYY>.jsonl              један ред по производу (метаподаци + статистика)
  istorija-<YYYY-YYYY>--qa-<alg>.zip  све анализе сезоне (statistika.json, slojevi, manifesti)
  atlas/                              обојени слојеви атласа FSC/GFSC (PNG)
  sp-javno/                           слојеви и карте годишњег SP (трајање, почетак, крај, квалитет)
"""
import csv, hashlib, json, re, sys, tempfile, zipfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'analiza'))
from odrediste import digest, require  # noqa: E402

VRSTE = ('FSC', 'GFSC', 'SP')


def katalog_iz_naziva(naziv, inv):
    """Реконструкција каталошког записа из назива и историјског пописа (inventar_dnevnih.csv)."""
    m = re.search(r'_T34TDP_(\d{8})(T(\d{6}))?', naziv)
    require(m is not None, 'Neispravan naziv ' + naziv)
    d = m[1]
    start = f'{d[:4]}-{d[4:6]}-{d[6:8]}T' + (f'{m[3][:2]}:{m[3][2:4]}:{m[3][4:]}.000Z' if m[3] else '00:00:00.000Z')
    r = inv.get(naziv, {})
    return {'Id': r.get('id') or 'istorijski:' + naziv, 'Name': naziv, 'ContentDate': {'Start': start, 'End': start},
            'PublicationDate': None, 'ModificationDate': None, 'S3Path': r.get('s3_putanja'),
            'napomena': 'rekonstruisano iz istorijske arhive; datum izmene u katalogu nije sacuvan'}


def obradi_sezonu(paket, godina, inputs, cilj, limit=None):
    from operativni import pack, analiziraj, algoritam
    import atlas
    paket, inputs, cilj = Path(paket), Path(inputs), Path(cilj)
    cilj.mkdir(parents=True, exist_ok=True)
    (cilj / 'atlas').mkdir(exist_ok=True)
    (cilj / 'sp-javno').mkdir(exist_ok=True)
    granica = inputs / 'granica_radna.geojson'
    inv = {}
    with open(inputs / 'inventar_dnevnih.csv', encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            inv[r['naziv']] = r
    alg = algoritam()
    sez = f'{godina}-{godina + 1}'
    paket_sha = digest(paket)
    redovi, greske = [], []
    with zipfile.ZipFile(paket) as z, tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        require(hashlib.sha256(z.read('granica_radna.geojson')).hexdigest() == digest(granica), 'Granica arhive se razlikuje od radne granice')
        uspesno = json.loads(z.read('USPESNO.json'))
        require(uspesno['sezona'] == f'{godina}/{godina + 1}', 'Pogresna sezona paketa')
        man = [json.loads(l) for l in z.read('manifest.jsonl').splitlines() if l.strip()]
        po_proizvodu = {}
        for m in man:
            p = PurePosixPath(m['datoteka'])
            if len(p.parts) == 3 and p.parts[0] in VRSTE and '_T34TDP_' in p.parts[1]:
                po_proizvodu.setdefault((p.parts[0], p.parts[1]), []).append(m)
        analize = tmp / 'analize'
        analize.mkdir()
        for i, ((vrsta, naziv), slojevi) in enumerate(sorted(po_proizvodu.items(), key=lambda x: x[0][1]), 1):
            if limit and i > limit:
                break
            try:
                root = tmp / 'p'
                if root.exists():
                    for x in root.iterdir():
                        x.unlink()
                else:
                    root.mkdir()
                rec = []
                for m in slojevi:
                    ime = PurePosixPath(m['datoteka']).name
                    b = z.read(m['datoteka'])
                    require(hashlib.sha256(b).hexdigest() == m['sha256_izlaza'], 'SHA sloja ' + ime)
                    (root / ime).write_bytes(b)
                    rec.append({**m, 'datoteka': ime})
                k = katalog_iz_naziva(naziv, inv)
                (root / 'manifest.json').write_text(json.dumps({'proizvod': vrsta, 'katalog': k, 'granica_sha256': digest(granica),
                                                                'slojevi': rec, 'izvor': f'RAJAC-SNEG-{godina}.zip'},
                                                               ensure_ascii=False, indent=2), encoding='utf-8')
                pz = tmp / (naziv + '.zip')
                pack(root, pz)
                kljuc = naziv + '--istorija'
                sz = analize / (kljuc + '--qa-' + alg + '.zip')
                sp = vrsta == 'SP'
                stat = analiziraj(pz, granica, sz, kljuc, karte=sp)
                stat['oznaka'] = atlas.oznaka(naziv, kljuc)
                stat['atlas'] = atlas.slojevi_iz_analize(sz, stat['datum_proizvoda'], vrsta, cilj / ('sp-javno' if sp else 'atlas'), naziv, kljuc)
                if sp:  # SP: један производ по сезони, статичке карте иду у јавни део
                    stat['karte'] = atlas.karte_iz_analize(sz, stat['datum_proizvoda'], vrsta, cilj / 'sp-javno', naziv, kljuc)
                redovi.append({'kljuc': kljuc, 'vrsta': vrsta, 'katalog': k, 'sezona': f'{godina}/{godina + 1}',
                               'sirovi_zip': f'RAJAC-SNEG-{godina}.zip#{vrsta}/{naziv}', 'sirovi_sha': paket_sha,
                               'sirovi_bajtova': sum(int(m.get('velicina_originala') or 0) for m in slojevi),
                               'proizvodni_paket_sha': digest(pz), 'analiza_clan': sz.name, 'algoritam': alg, 'statistika': stat})
                pz.unlink()
            except Exception as e:  # производ се бележи, остали се настављају
                greske.append({'naziv': naziv, 'tip': type(e).__name__, 'poruka': str(e)[:160]})
            if i % 50 == 0:
                print(f'{sez}: {i}/{len(po_proizvodu)}', flush=True)
        zbir = cilj / f'istorija-{sez}--qa-{alg}.zip'
        with zipfile.ZipFile(zbir, 'w', compression=zipfile.ZIP_STORED) as out:
            for f in sorted(analize.iterdir()):
                info = zipfile.ZipInfo(f.name, date_time=(1980, 1, 1, 0, 0, 0))
                out.writestr(info, f.read_bytes())
    zbir_sha = digest(zbir)
    with open(cilj / f'istorija-{godina}.jsonl', 'w', encoding='utf-8') as f:
        for r in redovi:
            r.update({'analiza_zip': zbir.name, 'analiza_sha': zbir_sha})
            f.write(json.dumps(r, ensure_ascii=False, allow_nan=False) + '\n')
    izv = {'sezona': f'{godina}/{godina + 1}', 'paket': paket.name, 'paket_sha256': paket_sha, 'proizvoda_u_paketu': len(po_proizvodu),
           'obradjeno': len(redovi), 'greske': greske, 'po_vrsti': {v: sum(1 for r in redovi if r['vrsta'] == v) for v in VRSTE},
           'algoritam': alg}
    (cilj / f'istorija-{godina}-izvestaj.json').write_text(json.dumps(izv, ensure_ascii=False, indent=1), encoding='utf-8')
    print('ISTORIJA:', json.dumps({k: v for k, v in izv.items() if k != 'greske'} | {'gresaka': len(greske)}, ensure_ascii=False), flush=True)
    return izv


if __name__ == '__main__':
    import argparse
    a = argparse.ArgumentParser()
    a.add_argument('paket', type=Path)
    a.add_argument('godina', type=int)
    a.add_argument('--input', type=Path, default=Path('ulazi'))
    a.add_argument('--cilj', type=Path, default=Path('istorija'))
    a.add_argument('--limit', type=int)
    x = a.parse_args()
    sys.path.insert(0, str(x.input.resolve()))
    izv = obradi_sezonu(x.paket, x.godina, x.input, x.cilj, x.limit)
    require(not izv['greske'] or len(izv['greske']) < 0.05 * max(1, izv['proizvoda_u_paketu']), 'Previse gresaka u obradi istorije')
