"""Чување историјских и оперативних пакета на GitHub-у пре истека.

popis:   излистава све пакете, рок истека и бира најновији неистекли примерак по називу.
priprema: из преузетог ZIP-а извлачи изворни пакет (ако је већ једном освежен, он је
          умотан као једина датотека), проверава SHA-256 према контролном отиску и,
          за годишње пакете, комплетан садржај (proveri_arhivu.verify).
prenos:  проверени изворни пакет трајно поставља на сервер (FTPS из GitHub Secrets или
          локална фасцикла за пробу) у istorijska-arhiva/, уз SHA маркер; постојећи пакет
          се никад не преписује, а пренос се потврђује хешом прочитаним са сервера.
stanje-servera: за сваки историјски пакет проверава да ли је на серверу потпун и исправан.
Ништа се не брише; стари примерци истичу сами.
"""
import argparse, csv, hashlib, json, os, subprocess, sys, zipfile
from datetime import datetime, timezone
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOREN / 'operativni'))
ISTORIJSKI = [f'RAJAC-SNEG-{g}' for g in range(2016, 2026)] + ['RAJAC-SNEG-2016-2017', 'RAJAC-DNEVNI-SNEG-2016-2026']
OPERATIVNI = ['RAJAC-LAB-PROBNO-ODREDISTE']


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def otisci():
    o = {}
    with open(KOREN / 'operativni' / 'github-arhive.csv', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            o[r['naziv_zip'][:-4]] = {'sha256': r['sha256_originalnog_artifact_zip'], 'bajtova': int(r['bajtova']), 'red': r}
    for p in json.loads((KOREN / 'arhiva' / 'dodatni-paketi.json').read_text(encoding='utf-8'))['paketi']:
        o[p['naziv']] = {'sha256': p['sha256'], 'bajtova': p['bajtova'], 'red': None}
    return o


def svi_artefakti(repo):
    out, page = [], 1
    while True:
        r = json.loads(subprocess.check_output(['gh', 'api', f'repos/{repo}/actions/artifacts?per_page=100&page={page}']))
        out += r['artifacts']
        if len(r['artifacts']) < 100:
            return out
        page += 1


def popis(repo, prag_dana, svi, izlaz):
    sada = datetime.now(timezone.utc)
    najnoviji = {}
    for a in svi_artefakti(repo):
        if a['expired'] or a['name'] not in ISTORIJSKI + OPERATIVNI:
            continue
        if a['name'] not in najnoviji or a['created_at'] > najnoviji[a['name']]['created_at']:
            najnoviji[a['name']] = a
    tabela, matrica = [], []
    for ime in ISTORIJSKI + OPERATIVNI:
        a = najnoviji.get(ime)
        if not a:
            tabela.append({'naziv': ime, 'stanje': 'NEMA NEISTEKLOG PRIMERKA'})
            continue
        ističe = datetime.fromisoformat(a['expires_at'].replace('Z', '+00:00'))
        dana = round((ističe - sada).total_seconds() / 86400, 2)
        tabela.append({'naziv': ime, 'artifact_id': a['id'], 'bajtova': a['size_in_bytes'], 'istice_utc': a['expires_at'], 'dana_do_isteka': dana})
        if ime in ISTORIJSKI and (svi or dana < prag_dana):
            matrica.append({'ime': ime, 'id': a['id']})
    rezultat = {'provereno_utc': sada.isoformat(timespec='seconds'), 'prag_dana': prag_dana, 'paketi': tabela, 'za_osvezavanje': matrica}
    Path(izlaz).write_text(json.dumps(rezultat, ensure_ascii=False, indent=1), encoding='utf-8')
    for t in tabela:
        print('ROK', json.dumps(t, ensure_ascii=False))
    nedostaju = [t['naziv'] for t in tabela if t.get('stanje') and t['naziv'] in ISTORIJSKI]
    if nedostaju:
        print('UPOZORENJE: istorijski paketi bez neisteklog primerka:', nedostaju)
    return rezultat


def priprema(ime, preuzeto, cilj):
    o = otisci()[ime]
    cilj = Path(cilj)
    cilj.mkdir(parents=True, exist_ok=True)
    izvor = cilj / f'{ime}.zip'
    with zipfile.ZipFile(preuzeto) as z:
        imena = [i.filename for i in z.infolist() if not i.is_dir()]
        if imena == [f'{ime}.zip']:          # већ освежен: изворни пакет је умотан
            with z.open(imena[0]) as s, open(izvor, 'wb') as d:
                while b := s.read(1 << 20):
                    d.write(b)
        else:                                 # изворни примерак
            os.replace(preuzeto, izvor)
    s = sha(izvor)
    if s != o['sha256'] or izvor.stat().st_size != o['bajtova']:
        raise SystemExit(f'{ime}: SHA-256 ili velicina se ne poklapa sa kontrolnim otiskom; ne osvezavam')
    if o['red']:
        import proveri_arhivu
        proveri_arhivu.verify(izvor, o['red'])
        print(f'SADRZAJ OK {ime}: {o["red"]["proizvodi"]} proizvoda, {o["red"]["datoteke"]} slojeva')
    else:
        with zipfile.ZipFile(izvor) as z:
            bad = z.testzip()
            if bad:
                raise SystemExit(f'{ime}: ostecena datoteka {bad}')
            print(f'SADRZAJ OK {ime}: {len(z.infolist())} stavki, CRC provereno')
    print(f'SHA OK {ime} {s}')


def prenos(ime, paket, lokalno=None):
    from odrediste import iz_okruzenja
    o = otisci()[ime]
    require_ok = sha(paket) == o['sha256'] and Path(paket).stat().st_size == o['bajtova']
    if not require_ok:
        raise SystemExit(f'{ime}: paket nije proveren (SHA/velicina); ne prenosim')
    with iz_okruzenja(lokalno) as d:
        s = d.upload('istorijska-arhiva', paket, f'{ime}.zip')
        if not d.complete('istorijska-arhiva', f'{ime}.zip', o['sha256']):
            raise SystemExit(f'{ime}: prenos nije potvrdjen hesom sa servera')
    print(f'PRENOS OK {ime} {s}')
    return s


def stanje_servera(lokalno=None, izlaz=None):
    from odrediste import iz_okruzenja
    o = otisci()
    tabela = []
    with iz_okruzenja(lokalno) as d:
        for ime in ISTORIJSKI:
            ok = d.complete('istorijska-arhiva', f'{ime}.zip', o[ime]['sha256'])
            tabela.append({'naziv': ime, 'na_serveru_ispravno': ok})
            print('SERVER', ime, 'OK' if ok else 'NEDOSTAJE ILI NEISPRAVNO')
    if izlaz:
        Path(izlaz).write_text(json.dumps(tabela, ensure_ascii=False, indent=1), encoding='utf-8')
    return all(t['na_serveru_ispravno'] for t in tabela), tabela


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('popis'); p.add_argument('--repo', required=True); p.add_argument('--prag-dana', type=float, default=30); p.add_argument('--svi', action='store_true'); p.add_argument('--izlaz', default='popis-arhive.json')
    q = sub.add_parser('priprema'); q.add_argument('ime'); q.add_argument('preuzeto'); q.add_argument('cilj')
    r = sub.add_parser('prenos'); r.add_argument('ime'); r.add_argument('paket'); r.add_argument('--lokalno')
    s = sub.add_parser('stanje-servera'); s.add_argument('--lokalno'); s.add_argument('--izlaz')
    x = a.parse_args()
    if x.cmd == 'popis':
        popis(x.repo, x.prag_dana, x.svi, x.izlaz)
    elif x.cmd == 'priprema':
        priprema(x.ime, x.preuzeto, x.cilj)
    elif x.cmd == 'prenos':
        prenos(x.ime, x.paket, x.lokalno)
    else:
        ok, _ = stanje_servera(x.lokalno, x.izlaz)
        sys.exit(0 if ok else 1)
