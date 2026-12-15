"""Пресељење привременог одредишта (GitHub артефакт) на сервер, без поновног преузимања и обраде.

Сваку датотеку са SHA маркером из локалне фасцикле преноси на сервер (FTPS) и потврђује
хешом прочитаним са сервера. Непроменљиве датотеке (dnevni-proizvodi, rezultati-ulaz,
istorijska-arhiva, atlas) се никад не преписују; база, резервне копије, дневници и јавни
изводи се мењају атомски. Датотека без исправног маркера у извору се не преноси.
Ако сервер већ има своју, другачију базу, пресељење се не покреће (не спаја две базе).

Употреба:
  python operativni/seli.py --izvor odrediste [--atlas atlas-dir] [--lokalno-cilj dir]
Без --lokalno-cilj користи FTPS из GitHub Secrets (RAJAC_FTPS_*).
"""
import argparse, json, sys, tempfile, zipfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from odrediste import FASCIKLE, LokalnoOdrediste, iz_okruzenja, digest, require  # noqa: E402

PROMENLJIVE = {'baza', 'javno', 'backup', 'logovi'}
REDOSLED = ('dnevni-proizvodi', 'rezultati-ulaz', 'istorijska-arhiva', 'atlas', 'backup', 'logovi', 'javno', 'baza')


def spakuj_atlas(atlas, tmp):
    """Слојеви старијих сезона: један ZIP по сезони (atlas-YYYY-YYYY.zip), детерминистички.

    Хиљаде малих PNG датотека се тако преносе као десетак пакета; podaci.php чита слој из пакета.
    """
    po_sez = defaultdict(list)
    for p in sorted(Path(atlas).glob('sloj-*.png')):
        d = date.fromisoformat(p.name[5:15])
        g = d.year if d.month >= 9 else d.year - 1
        po_sez[g].append(p)
    out = []
    for g, lista in sorted(po_sez.items()):
        z = Path(tmp) / f'atlas-{g}-{g + 1}.zip'
        with zipfile.ZipFile(z, 'w', compression=zipfile.ZIP_STORED) as zz:
            for p in lista:
                zz.writestr(zipfile.ZipInfo(p.name, date_time=(1980, 1, 1, 0, 0, 0)), p.read_bytes())
        out.append(z)
    return out


def seli(izvor, cilj, atlas=None, ispis=print, zameni_bazu=False):
    izvor = LokalnoOdrediste(izvor)
    c, greske = Counter(), []
    with cilj:
        mb = izvor.marker('baza', 'ledger.sqlite')
        require(mb is not None, 'Izvor nema bazu sa markerom')
        if 'ledger.sqlite' in cilj.names('baza') and not cilj.complete('baza', 'ledger.sqlite', mb) and not zameni_bazu:
            raise RuntimeError('Server vec ima drugu bazu; preseljenje bi je zamenilo. Prekidam bez izmena.')
        for folder in REDOSLED:
            imena = sorted(n for n in izvor.names(folder) if not n.endswith(('.sha256', '.part')))
            for n in imena:
                m = izvor.marker(folder, n)
                p = izvor.root / folder / n
                if m is None or digest(p) != m:
                    greske.append(f'{folder}/{n}: izvor bez ispravnog markera')
                    continue
                try:
                    if folder in PROMENLJIVE:
                        cilj.replace(folder, p, n)
                    elif cilj.complete(folder, n, m):
                        c['vec_na_serveru'] += 1
                        continue
                    else:
                        cilj.upload(folder, p, n)
                    c['preneto'] += 1
                except RuntimeError as e:
                    greske.append(f'{folder}/{n}: {e}')
            ispis(f'SELI {folder}: {len(imena)} datoteka', flush=True)
        if atlas:
            with tempfile.TemporaryDirectory() as tmp:
                for z in spakuj_atlas(atlas, tmp):
                    s = digest(z)
                    if cilj.complete('atlas', z.name, s):
                        c['atlas_vec_na_serveru'] += 1
                        continue
                    cilj.upload('atlas', z, z.name)
                    c['atlas_preneto'] += 1
            ispis(f"SELI atlas (istorijski slojevi, ZIP po sezoni): {c['atlas_preneto']} preneto, {c['atlas_vec_na_serveru']} vec na serveru", flush=True)
    rez = {'counts': dict(c), 'greske': greske, 'status': 'success' if not greske else 'partial'}
    ispis('SELI REZULTAT:', json.dumps(rez, ensure_ascii=False), flush=True)
    return rez


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('--izvor', required=True, type=Path)
    a.add_argument('--atlas', type=Path)
    a.add_argument('--lokalno-cilj', type=Path)
    x = a.parse_args()
    require(all((x.izvor / f).is_dir() for f in ('baza', 'javno')), 'Izvor nije odrediste laboratorije')
    r = seli(x.izvor, iz_okruzenja(x.lokalno_cilj), x.atlas)
    sys.exit(0 if r['status'] == 'success' else 1)
