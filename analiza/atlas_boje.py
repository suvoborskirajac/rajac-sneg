"""Фиксне класе и боје карата и слојева атласа (исте за све датуме и сезоне).

Снежна фракција пиксела (FSC/GFSC) и годишња фенологија (SP: SCD, SCO, SCM, SCD-QA).
„Нема поузданог осматрања“ и „нема податка“ су увек сиви, никада боја најниже класе.
"""
from datetime import date
import numpy as np

# Снежна фракција: (од, до искључиво, RGBA, опис). Испод 5 % није „без снега“: производ
# у том пикселу не открива значајан снег, али мали удео снега није искључен.
FRAKCIJA = [
    (0, 5, (205, 170, 125, 150), 'испод 5 % (снег није значајно откривен)'),
    (5, 25, (198, 219, 239, 190), '5–25 %'),
    (25, 50, (107, 174, 214, 210), '25–50 %'),
    (50, 75, (33, 113, 181, 225), '50–75 %'),
    (75, 101, (8, 48, 107, 235), '75–100 %'),
]
SIVO_NEMA = '#787878'
SIVO_NEDEF = '#c8c8c8'
IZVAN, NEMA, NEDEF = 65534, 65535, 65533

SCD = [(0, 1, '#e8dcc8', '0 дана (снег није откривен)'), (1, 30, '#deebf7', '1–29 дана'), (30, 60, '#9ecae1', '30–59 дана'),
       (60, 90, '#4292c6', '60–89 дана'), (90, 120, '#2171b5', '90–119 дана'), (120, 367, '#08306b', '120 дана и више')]
QA = [(0, '#1a9641', '0 висок'), (1, '#a6d96a', '1 средњи'), (2, '#fdae61', '2 низак'), (3, '#d7191c', '3 минималан (и сваки SCD < 60 дана)')]
# Почетак/крај по календарском месецу сезоне (октобар ... мај и касније).
FENO = [('#fff5eb', 'до краја октобра'), ('#fdd0a2', 'новембар'), ('#fd8d3c', 'децембар'), ('#d94801', 'јануар'),
        ('#a63603', 'фебруар'), ('#7f2704', 'март'), ('#54278f', 'април'), ('#3f007d', 'мај и касније')]


def granice_meseci(pocetak):
    out = []
    for i in range(12):
        y, m = pocetak.year + (1 if i >= 4 else 0), (8 + i) % 12 + 1
        out.append((date(y, m, 1) - pocetak).days)
    return out


def sp_klase(k, a, pocetak):
    """Враћа (индекс класе по пикселу, -1 изван ПИО; легенда [(боја, опис)]).
    Последње две класе су увек „нема податка“ и, за SCO/SCM, „није дефинисано (SCD < 60 дана)“."""
    a = np.asarray(a).astype(np.int64)
    kl = np.full(a.shape, -1, dtype=np.int16)
    if k == 'scd':
        leg = [(c, o) for _, _, c, o in SCD]
        for i, (od, do, _, _) in enumerate(SCD):
            kl[(a >= od) & (a < do) & (a < NEDEF)] = i
    elif k == 'qa':
        leg = [(c, o) for _, c, o in QA]
        for i, (v, _, _) in enumerate(QA):
            kl[a == v] = i
    elif k in ('sco', 'scm'):
        leg = list(FENO)
        gm = granice_meseci(pocetak)
        # класе: <нов (дан < 1. нов), нов, дец, јан, феб, мар, апр, ≥мај
        pr = [gm[2], gm[3], gm[4], gm[5], gm[6], gm[7], gm[8]]
        v = (a < NEDEF)
        kl[v] = np.digitize(a[v], pr)
        leg.append((SIVO_NEDEF, 'није дефинисано: SCD < 60 дана'))
        kl[a == NEDEF] = len(leg) - 1
    else:
        raise ValueError(k)
    leg.append((SIVO_NEMA, 'нема податка'))
    kl[a == NEMA] = len(leg) - 1
    kl[a == IZVAN] = -1
    return kl, leg


def hex_rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def legenda_sp(k, pocetak=date(2021, 9, 1)):
    """Легенда за JSON (api-atlas.json); опис класа не зависи од сезоне."""
    _, leg = sp_klase(k, np.zeros((1, 1)), pocetak)
    jed = {'scd': 'дана са снегом у сезони', 'sco': 'датум почетка најдужег снежног периода',
           'scm': 'датум краја најдужег снежног периода', 'qa': 'оцена квалитета процене трајања (SCD-QA)'}[k]
    return {'jedinica': jed, 'klase': [{'boja': c, 'opis': o} for c, o in leg]}
