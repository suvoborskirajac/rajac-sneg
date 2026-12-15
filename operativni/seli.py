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
import argparse, json, sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from odrediste import FASCIKLE, LokalnoOdrediste, iz_okruzenja, digest, require  # noqa: E402

PROMENLJIVE = {'baza', 'javno', 'backup', 'logovi'}
REDOSLED = ('dnevni-proizvodi', 'rezultati-ulaz', 'istorijska-arhiva', 'atlas', 'backup', 'logovi', 'javno', 'baza')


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
            for p in sorted(Path(atlas).glob('sloj-*.png')):
                s = digest(p)
                if cilj.complete('atlas', p.name, s):
                    c['atlas_vec_na_serveru'] += 1
                    continue
                cilj.upload('atlas', p, p.name)
                c['atlas_preneto'] += 1
            ispis(f"SELI atlas (istorijski slojevi): {c['atlas_preneto']} preneto, {c['atlas_vec_na_serveru']} vec na serveru", flush=True)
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
